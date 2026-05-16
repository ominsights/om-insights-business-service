"""Business Mode payment activation methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.business_mode.payments.dependencies import *


class PaymentActivationMixin:
    """Internal service slice mixed into the public facade."""

    def confirm_checkout_payment(
        self,
        *,
        business_id: str,
        user_id: str | None,
        provider_order_id: str,
        provider_payment_id: str,
        provider_signature: str,
    ) -> dict[str, Any]:
        intent_doc = self._checkout_repo.find_by_provider_order(
            provider_order_id,
            is_test=self._settings.razorpay_test_mode,
        )
        if not intent_doc:
            raise ValueError("Checkout intent was not found")
        intent = CheckoutIntent.model_validate(_strip_id(intent_doc))
        if intent.business_id != business_id:
            raise ValueError("Checkout intent does not belong to this business")
        if not self._adapter.verify_checkout_signature(
            provider_order_id=intent.provider_order_id or provider_order_id,
            provider_payment_id=provider_payment_id,
            signature=provider_signature,
        ):
            raise ValueError("Invalid Razorpay checkout signature")

        payment = self._adapter.fetch_payment(provider_payment_id)
        if payment.provider_order_id != intent.provider_order_id:
            raise ValueError("Payment order does not match checkout intent")
        if payment.amount_inr != intent.amount_inr:
            raise ValueError("Payment amount does not match checkout intent")
        if payment.currency.upper() != intent.currency.upper():
            raise ValueError("Payment currency does not match checkout intent")
        if payment.status != "captured":
            raise ValueError("Payment is not captured yet")

        # Live money invariant: a checkout signature is not enough by itself.
        # We fetch Razorpay payment details server-side and activate only after
        # order, amount, currency, and captured status all match the intent.
        result = self._activate_captured_intent(
            intent=intent,
            provider_payment_id=payment.provider_payment_id,
            amount_inr=payment.amount_inr,
            currency=payment.currency,
            captured_at=payment.captured_at or _now(),
            is_test=payment.is_test,
            metadata={
                **payment.payload_metadata,
                "confirmation_source": "checkout_signature_and_provider_fetch",
                "confirmed_by_user_id": user_id,
                "payment_method": payment.method,
            },
        )
        logger.info(
            "Checkout payment confirmed",
            component="PaymentService",
            operation="confirm_checkout_payment",
            business_id=business_id,
            user_id=user_id,
            provider_order_id=intent.provider_order_id,
            provider_payment_id=payment.provider_payment_id,
            plan_code=intent.plan_code.value,
            amount_inr=payment.amount_inr,
            currency=payment.currency,
            is_test=payment.is_test,
        )
        return {"status": "confirmed", **result}

    def _activate_captured_intent(
        self,
        *,
        intent: CheckoutIntent,
        provider_payment_id: str,
        amount_inr: int,
        currency: str,
        captured_at: datetime,
        is_test: bool,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # The only place annual paid access is activated. Keep this path
        # idempotent and provider-truth based when switching to live keys.
        existing_payment_doc = self._payment_repo.find_by_provider_payment(
            provider_payment_id,
            is_test=is_test,
        )
        if (
            existing_payment_doc
            and existing_payment_doc.get("status") == PaymentStatus.CAPTURED.value
        ):
            payment = PaymentRecord.model_validate(_strip_id(existing_payment_doc))
            self._checkout_repo.mark_status(
                intent.checkout_intent_id, CheckoutIntentStatus.CAPTURED.value
            )
            self._create_invoice(intent, payment)
            logger.info(
                "Captured payment replay ignored",
                component="PaymentService",
                operation="activate_captured_intent",
                business_id=intent.business_id,
                checkout_intent_id=intent.checkout_intent_id,
                provider_order_id=intent.provider_order_id,
                provider_payment_id=provider_payment_id,
                plan_code=intent.plan_code.value,
                is_test=is_test,
            )
            return {
                "handled": True,
                "business_id": intent.business_id,
                "plan_code": intent.plan_code.value,
                "idempotent": True,
            }
        payment = PaymentRecord(
            business_id=intent.business_id,
            checkout_intent_id=intent.checkout_intent_id,
            plan_code=intent.plan_code,
            billing_cycle=intent.billing_cycle,
            provider=intent.provider,
            provider_payment_id=provider_payment_id,
            provider_order_id=intent.provider_order_id,
            provider_subscription_id=intent.provider_subscription_id,
            amount_inr=amount_inr,
            currency=currency,
            status=PaymentStatus.CAPTURED,
            captured_at=captured_at,
            is_test=is_test,
            metadata=metadata or {},
        )
        payment_doc = self._payment_repo.upsert_by_provider_payment(
            provider_payment_id,
            payment.model_dump(mode="python"),
        )
        payment = PaymentRecord.model_validate(_strip_id(payment_doc))
        period_start = captured_at
        period_end = period_start + timedelta(days=365)
        self._subscription_service.transition_status(
            business_id=intent.business_id,
            new_status=SubscriptionStatus.ACTIVE,
            updated_by=intent.user_id,
            plan_code=intent.plan_code,
            period_start=period_start,
            period_end=period_end,
            provider=intent.provider,
            provider_subscription_id=intent.provider_subscription_id,
            provider_order_id=intent.provider_order_id,
            provider_payment_id=provider_payment_id,
            billing_cycle=intent.billing_cycle.value,
            is_test=is_test,
        )
        self._subscription_service.handle_paid_activation(
            intent.business_id, intent.plan_code
        )
        self._checkout_repo.mark_status(
            intent.checkout_intent_id, CheckoutIntentStatus.CAPTURED.value
        )
        self._create_invoice(intent, payment)
        logger.info(
            "Captured payment activated subscription",
            component="PaymentService",
            operation="activate_captured_intent",
            business_id=intent.business_id,
            checkout_intent_id=intent.checkout_intent_id,
            provider_order_id=intent.provider_order_id,
            provider_payment_id=provider_payment_id,
            plan_code=intent.plan_code.value,
            amount_inr=amount_inr,
            currency=currency,
            is_test=is_test,
            period_end=period_end,
        )
        return {
            "handled": True,
            "business_id": intent.business_id,
            "plan_code": intent.plan_code.value,
        }

    def _create_invoice(self, intent: CheckoutIntent, payment: PaymentRecord) -> None:
        profile = self.get_billing_profile(intent.business_id)
        invoice = InvoiceRecord(
            business_id=intent.business_id,
            payment_id=payment.payment_id,
            checkout_intent_id=intent.checkout_intent_id,
            plan_code=intent.plan_code,
            billing_cycle=intent.billing_cycle,
            amount_inr=payment.amount_inr,
            currency=payment.currency,
            tax_amount_inr=None,
            tax_breakdown=None,
            gstin=profile.gstin if profile else None,
            billing_state_code=profile.billing_state_code if profile else None,
            tax_treatment=profile.tax_treatment if profile else "unknown",
            is_test=payment.is_test,
        )
        self._invoice_repo.create(invoice.model_dump(mode="python"))
