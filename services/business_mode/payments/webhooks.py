"""Business Mode payment webhooks methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.business_mode.payments.dependencies import *


class PaymentWebhooksMixin:
    """Internal service slice mixed into the public facade."""

    def process_webhook(
        self,
        *,
        raw_body: bytes,
        signature: str | None,
        provider_event_id: str | None = None,
    ) -> dict[str, Any]:
        started = perf_counter()
        # Live money invariant: process provider-authenticated raw webhook
        # bytes only. Never accept browser state as activation truth.
        if not self._adapter.verify_webhook_signature(raw_body, signature):
            logger.warning(
                "Payment webhook rejected",
                component="PaymentService",
                operation="process_webhook",
                reason="invalid_signature",
                payload_bytes=len(raw_body),
                is_test=self._settings.razorpay_test_mode,
            )
            raise ValueError("Invalid Razorpay webhook signature")
        event = self._adapter.parse_webhook(raw_body)
        if provider_event_id:
            event = replace(event, provider_event_id=provider_event_id)
        record = WebhookEventRecord(
            provider_event_id=event.provider_event_id,
            event_type=event.event_type,
            is_test=event.is_test,
            provider_payment_id=event.provider_payment_id,
            provider_order_id=event.provider_order_id,
            provider_subscription_id=event.provider_subscription_id,
            payload_metadata=event.payload_metadata,
        )
        _, created = self._webhook_repo.insert_received(
            record.model_dump(mode="python")
        )
        if not created:
            logger.info(
                "Payment webhook duplicate ignored",
                component="PaymentService",
                operation="process_webhook",
                provider_event_id=event.provider_event_id,
                event_type=event.event_type,
                provider_order_id=event.provider_order_id,
                provider_payment_id=event.provider_payment_id,
                is_test=event.is_test,
            )
            return {"status": "duplicate", "event_id": event.provider_event_id}
        try:
            result = self._dispatch_webhook_event(event)
        except Exception as exc:
            duration_ms = int((perf_counter() - started) * 1000)
            self._webhook_repo.mark_failed(
                event.provider_event_id,
                is_test=event.is_test,
                error=str(exc),
                duration_ms=duration_ms,
            )
            logger.error(
                "Payment webhook failed",
                component="PaymentService",
                operation="process_webhook",
                provider_event_id=event.provider_event_id,
                event_type=event.event_type,
                provider_order_id=event.provider_order_id,
                provider_payment_id=event.provider_payment_id,
                is_test=event.is_test,
                duration_ms=duration_ms,
                error_type=type(exc).__name__,
            )
            raise
        duration_ms = int((perf_counter() - started) * 1000)
        self._webhook_repo.mark_processed(
            event.provider_event_id, is_test=event.is_test, duration_ms=duration_ms
        )
        logger.info(
            "Payment webhook processed",
            component="PaymentService",
            operation="process_webhook",
            provider_event_id=event.provider_event_id,
            event_type=event.event_type,
            provider_order_id=event.provider_order_id,
            provider_payment_id=event.provider_payment_id,
            is_test=event.is_test,
            handled=result.get("handled"),
            duration_ms=duration_ms,
        )
        return {"status": "processed", "event_id": event.provider_event_id, **result}

    def _dispatch_webhook_event(self, event: ProviderWebhookEvent) -> dict[str, Any]:
        if event.event_type in {"payment.captured", "subscription.charged"}:
            return self._handle_payment_captured(event)
        if event.event_type == "payment.failed":
            return self._handle_payment_failed(event)
        return {"handled": False, "event_type": event.event_type}

    def _handle_payment_captured(self, event: ProviderWebhookEvent) -> dict[str, Any]:
        if not event.provider_order_id:
            return {"handled": False, "reason": "missing_order_id"}
        intent_doc = self._checkout_repo.find_by_provider_order(
            event.provider_order_id, is_test=event.is_test
        )
        if not intent_doc:
            return {"handled": False, "reason": "checkout_intent_not_found"}
        intent = CheckoutIntent.model_validate(_strip_id(intent_doc))
        if event.amount_inr is None:
            raise ValueError("Captured payment amount is missing")
        if event.amount_inr != intent.amount_inr:
            raise ValueError("Captured payment amount does not match checkout intent")
        if event.currency.upper() != intent.currency.upper():
            raise ValueError("Captured payment currency does not match checkout intent")
        provider_payment_id = (
            event.provider_payment_id or f"unknown_payment:{event.provider_order_id}"
        )
        return self._activate_captured_intent(
            intent=intent,
            provider_payment_id=provider_payment_id,
            amount_inr=event.amount_inr,
            currency=event.currency or intent.currency,
            captured_at=event.captured_at or _now(),
            is_test=event.is_test,
            metadata={**event.payload_metadata, "confirmation_source": "webhook"},
        )

    def _handle_payment_failed(self, event: ProviderWebhookEvent) -> dict[str, Any]:
        if not event.provider_order_id:
            return {"handled": False, "reason": "missing_order_id"}
        intent_doc = self._checkout_repo.find_by_provider_order(
            event.provider_order_id, is_test=event.is_test
        )
        if not intent_doc:
            return {"handled": False, "reason": "checkout_intent_not_found"}
        intent = CheckoutIntent.model_validate(_strip_id(intent_doc))
        provider_payment_id = (
            event.provider_payment_id or f"failed_payment:{event.provider_order_id}"
        )
        payment = PaymentRecord(
            business_id=intent.business_id,
            checkout_intent_id=intent.checkout_intent_id,
            plan_code=intent.plan_code,
            billing_cycle=intent.billing_cycle,
            provider=intent.provider,
            provider_payment_id=provider_payment_id,
            provider_order_id=intent.provider_order_id,
            amount_inr=event.amount_inr or intent.amount_inr,
            currency=event.currency or intent.currency,
            status=PaymentStatus.FAILED,
            failure_code=event.failure_code,
            failure_reason=event.failure_reason,
            is_test=event.is_test,
        )
        self._payment_repo.upsert_by_provider_payment(
            provider_payment_id, payment.model_dump(mode="python")
        )
        if intent.status == CheckoutIntentStatus.CAPTURED:
            logger.warning(
                "Ignoring failed webhook for already captured checkout",
                component="PaymentService",
                operation="handle_payment_failed",
                business_id=intent.business_id,
                checkout_intent_id=intent.checkout_intent_id,
                provider_order_id=intent.provider_order_id,
                provider_payment_id=provider_payment_id,
                plan_code=intent.plan_code.value,
                is_test=event.is_test,
            )
            return {
                "handled": True,
                "business_id": intent.business_id,
                "plan_code": intent.plan_code.value,
                "reason": "checkout_already_captured",
            }
        self._checkout_repo.mark_status(
            intent.checkout_intent_id, CheckoutIntentStatus.FAILED.value
        )
        logger.info(
            "Payment failure recorded",
            component="PaymentService",
            operation="handle_payment_failed",
            business_id=intent.business_id,
            checkout_intent_id=intent.checkout_intent_id,
            provider_order_id=intent.provider_order_id,
            provider_payment_id=provider_payment_id,
            plan_code=intent.plan_code.value,
            is_test=event.is_test,
            failure_code=event.failure_code,
        )
        return {
            "handled": True,
            "business_id": intent.business_id,
            "plan_code": intent.plan_code.value,
        }
