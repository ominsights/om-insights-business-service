"""Payment use cases for Business Mode billing."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from time import perf_counter
from typing import Any

from shared_layer.logging import StructuredLogger

from adapters.payments.payment_adapters import (
    AnnualOrderRequest,
    PaymentProviderAdapter,
    ProviderWebhookEvent,
)
from config.settings import Settings
from models.business_mode.billing_models import (
    BillingCycle,
    BillingProfile,
    CheckoutIntent,
    CheckoutIntentStatus,
    EnterpriseInquiryRecord,
    EnterpriseInquiryRequest,
    InvoiceRecord,
    PaymentRecord,
    PaymentStatus,
    PlanChangeRequest,
    WebhookEventRecord,
)
from models.business_mode.enums import PlanCode, SubscriptionStatus
from repositories.business_mode.billing_repositories import (
    BillingProfileRepository,
    CheckoutIntentRepository,
    EnterpriseInquiryRepository,
    InvoiceRecordRepository,
    PaymentRecordRepository,
    PlanChangeRequestRepository,
    WebhookEventRepository,
)
from services.business_mode.plan_service import PlanService
from services.business_mode.subscription_service import SubscriptionService

logger = StructuredLogger.get_logger("business-service.payments")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _strip_id(doc: dict[str, Any] | None) -> dict[str, Any]:
    payload = dict(doc or {})
    payload.pop("_id", None)
    return payload


def _email_domain(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    return email.rsplit("@", 1)[-1].lower()


class PaymentService:
    """Creates checkouts and reconciles provider events into subscription state."""

    def __init__(
        self,
        *,
        plan_service: PlanService,
        subscription_service: SubscriptionService,
        checkout_repo: CheckoutIntentRepository,
        payment_repo: PaymentRecordRepository,
        billing_profile_repo: BillingProfileRepository,
        enterprise_inquiry_repo: EnterpriseInquiryRepository,
        invoice_repo: InvoiceRecordRepository,
        webhook_repo: WebhookEventRepository,
        plan_change_request_repo: PlanChangeRequestRepository,
        provider_adapter: PaymentProviderAdapter,
        settings: Settings,
    ):
        self._plan_service = plan_service
        self._subscription_service = subscription_service
        self._checkout_repo = checkout_repo
        self._payment_repo = payment_repo
        self._billing_profile_repo = billing_profile_repo
        self._enterprise_inquiry_repo = enterprise_inquiry_repo
        self._invoice_repo = invoice_repo
        self._webhook_repo = webhook_repo
        self._plan_change_request_repo = plan_change_request_repo
        self._adapter = provider_adapter
        self._settings = settings

    def create_checkout(
        self,
        *,
        business_id: str,
        user_id: str | None,
        plan_code: str | PlanCode,
        billing_cycle: str | BillingCycle = BillingCycle.ANNUAL,
        current_plan_code: str | PlanCode | None = PlanCode.FREE,
    ) -> CheckoutIntent:
        cycle = (
            billing_cycle
            if isinstance(billing_cycle, BillingCycle)
            else BillingCycle(str(billing_cycle))
        )
        if cycle != BillingCycle.ANNUAL:
            raise ValueError("Monthly checkout is not enabled yet")
        plan = self._plan_service.get_plan(plan_code)
        if not plan.self_serve_checkout_enabled:
            raise ValueError("This plan is not available for self-serve checkout")
        current_plan = self._plan_service.normalize_plan_code(current_plan_code)
        if self._plan_service.plan_rank(current_plan) >= self._plan_service.plan_rank(
            plan.plan_code
        ):
            raise ValueError("Self-serve checkout is only available for upgrades")
        amount = int(plan.price_annual_inr or 0)
        if amount <= 0:
            raise ValueError("Annual price is not configured for this plan")
        current = _now()
        logger.info(
            "Payment checkout requested",
            component="PaymentService",
            operation="create_checkout",
            business_id=business_id,
            user_id=user_id,
            plan_code=plan.plan_code.value,
            billing_cycle=cycle.value,
            current_plan_code=current_plan.value,
            is_test=self._settings.razorpay_test_mode,
        )
        existing_for_request = self._checkout_repo.find_open_for_request(
            business_id=business_id,
            plan_code=plan.plan_code.value,
            billing_cycle=cycle.value,
            is_test=self._settings.razorpay_test_mode,
            now=current,
        )
        if existing_for_request:
            if self._is_reusable_provider_checkout(existing_for_request):
                logger.info(
                    "Payment checkout reused",
                    component="PaymentService",
                    operation="create_checkout",
                    business_id=business_id,
                    user_id=user_id,
                    checkout_intent_id=existing_for_request.get("checkout_intent_id"),
                    provider_order_id=existing_for_request.get("provider_order_id"),
                    plan_code=plan.plan_code.value,
                    is_test=self._settings.razorpay_test_mode,
                )
                return CheckoutIntent.model_validate(_strip_id(existing_for_request))
            logger.warning(
                "Payment checkout not reusable; expiring before new order",
                component="PaymentService",
                operation="create_checkout",
                business_id=business_id,
                user_id=user_id,
                checkout_intent_id=existing_for_request.get("checkout_intent_id"),
                provider_order_id=existing_for_request.get("provider_order_id"),
                plan_code=plan.plan_code.value,
                is_test=self._settings.razorpay_test_mode,
            )
            self._expire_non_provider_checkout(existing_for_request)
        idempotency_key = self._checkout_key(
            business_id=business_id,
            plan_code=plan.plan_code,
            billing_cycle=cycle,
            now=current,
        )
        idempotency_key = self._fresh_checkout_key(
            idempotency_key,
            is_test=self._settings.razorpay_test_mode,
            now=current,
        )
        existing = self._checkout_repo.find_open_by_key(
            idempotency_key,
            is_test=self._settings.razorpay_test_mode,
            now=current,
        )
        if existing:
            if self._is_reusable_provider_checkout(existing):
                logger.info(
                    "Payment checkout reused by idempotency key",
                    component="PaymentService",
                    operation="create_checkout",
                    business_id=business_id,
                    user_id=user_id,
                    checkout_intent_id=existing.get("checkout_intent_id"),
                    provider_order_id=existing.get("provider_order_id"),
                    plan_code=plan.plan_code.value,
                    is_test=self._settings.razorpay_test_mode,
                )
                return CheckoutIntent.model_validate(_strip_id(existing))
            logger.warning(
                "Payment checkout idempotency key pointed to non-reusable order",
                component="PaymentService",
                operation="create_checkout",
                business_id=business_id,
                user_id=user_id,
                checkout_intent_id=existing.get("checkout_intent_id"),
                provider_order_id=existing.get("provider_order_id"),
                plan_code=plan.plan_code.value,
                is_test=self._settings.razorpay_test_mode,
            )
            self._expire_non_provider_checkout(existing)
        expires_at = current + timedelta(
            minutes=max(int(self._settings.payment_order_expiry_minutes), 1)
        )
        provider_checkout = self._adapter.create_annual_order(
            AnnualOrderRequest(
                business_id=business_id,
                user_id=user_id,
                plan_code=plan.plan_code.value,
                amount_inr=amount,
                currency="INR",
                receipt=f"{business_id}:{plan.plan_code.value}:annual:{int(current.timestamp())}",
                expires_at=expires_at,
                notes={
                    "business_id": business_id,
                    "plan_code": plan.plan_code.value,
                    "billing_cycle": cycle.value,
                },
            )
        )
        intent = CheckoutIntent(
            business_id=business_id,
            user_id=user_id,
            plan_code=plan.plan_code,
            billing_cycle=cycle,
            idempotency_key=idempotency_key,
            provider=provider_checkout.provider,
            provider_order_id=provider_checkout.provider_order_id,
            provider_subscription_id=provider_checkout.provider_subscription_id,
            provider_checkout_reference=provider_checkout.provider_checkout_reference,
            amount_inr=provider_checkout.amount_inr,
            currency=provider_checkout.currency,
            status=CheckoutIntentStatus.CREATED,
            is_test=self._settings.razorpay_test_mode,
            checkout_options=provider_checkout.checkout_options,
            expires_at=provider_checkout.expires_at,
        )
        self._checkout_repo.create(intent.model_dump(mode="python"))
        logger.info(
            "Payment checkout created",
            component="PaymentService",
            operation="create_checkout",
            business_id=business_id,
            user_id=user_id,
            checkout_intent_id=intent.checkout_intent_id,
            provider_order_id=intent.provider_order_id,
            plan_code=intent.plan_code.value,
            billing_cycle=intent.billing_cycle.value,
            amount_inr=intent.amount_inr,
            currency=intent.currency,
            is_test=intent.is_test,
        )
        return intent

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

    def get_billing_profile(self, business_id: str) -> BillingProfile | None:
        doc = self._billing_profile_repo.find_by_business(business_id)
        return BillingProfile.model_validate(_strip_id(doc)) if doc else None

    def upsert_billing_profile(
        self, business_id: str, fields: dict[str, Any]
    ) -> BillingProfile:
        profile = BillingProfile(
            business_id=business_id, **fields
        ).with_derived_tax_fields()
        doc = self._billing_profile_repo.upsert(
            business_id, profile.model_dump(mode="python")
        )
        return BillingProfile.model_validate(_strip_id(doc))

    def list_payments(
        self, business_id: str, *, limit: int = 50
    ) -> list[PaymentRecord]:
        return [
            PaymentRecord.model_validate(_strip_id(doc))
            for doc in self._payment_repo.list_by_business(business_id, limit=limit)
        ]

    def list_invoices(
        self, business_id: str, *, limit: int = 50
    ) -> list[InvoiceRecord]:
        return [
            InvoiceRecord.model_validate(_strip_id(doc))
            for doc in self._invoice_repo.list_by_business(business_id, limit=limit)
        ]

    def request_downgrade(
        self,
        *,
        business_id: str,
        user_id: str | None,
        target_plan_code: str | PlanCode,
        current_plan_code: str | PlanCode,
    ) -> PlanChangeRequest:
        current_plan = self._plan_service.normalize_plan_code(current_plan_code)
        target_plan = self._plan_service.normalize_plan_code(target_plan_code)
        if target_plan == PlanCode.ENTERPRISE:
            raise ValueError("Enterprise changes are handled by contract")
        if target_plan == current_plan:
            raise ValueError("You are already on this plan")
        if self._plan_service.plan_rank(target_plan) >= self._plan_service.plan_rank(
            current_plan
        ):
            raise ValueError("Downgrade requests only support lower plans")

        pending_doc = self._plan_change_request_repo.find_pending_downgrade(business_id)
        if pending_doc and pending_doc.get("target_plan_code") == target_plan.value:
            return PlanChangeRequest.model_validate(_strip_id(pending_doc))

        subscription = self._subscription_service.get_subscription(business_id)
        current = _now()
        effective_at = (
            subscription.period_end
            if subscription.period_end and subscription.period_end > current
            else None
        )
        request = PlanChangeRequest(
            business_id=business_id,
            user_id=user_id,
            current_plan_code=current_plan,
            target_plan_code=target_plan,
            effective_at=effective_at,
            note="Requested from Plan & Usage. Current paid access remains active until renewal.",
        )
        self._plan_change_request_repo.supersede_pending_downgrades(
            business_id,
            superseded_by=request.plan_change_request_id,
        )
        self._plan_change_request_repo.create(request.model_dump(mode="python"))
        logger.info(
            "Plan downgrade requested",
            component="PaymentService",
            operation="request_downgrade",
            business_id=business_id,
            user_id=user_id,
            current_plan_code=current_plan.value,
            target_plan_code=target_plan.value,
            effective_at=request.effective_at,
            plan_change_request_id=request.plan_change_request_id,
        )
        return request

    def get_pending_downgrade(self, business_id: str) -> PlanChangeRequest | None:
        doc = self._plan_change_request_repo.find_pending_downgrade(business_id)
        return PlanChangeRequest.model_validate(_strip_id(doc)) if doc else None

    def create_enterprise_inquiry(
        self,
        *,
        business_id: str,
        user_id: str | None,
        current_plan_code: str | PlanCode,
        request: EnterpriseInquiryRequest,
    ) -> EnterpriseInquiryRecord:
        current_plan = self._plan_service.normalize_plan_code(current_plan_code)
        inquiry = EnterpriseInquiryRecord(
            business_id=business_id,
            user_id=user_id,
            current_plan_code=current_plan,
            **request.model_dump(exclude_unset=True),
        )
        doc = self._enterprise_inquiry_repo.create(inquiry.model_dump(mode="python"))
        record = EnterpriseInquiryRecord.model_validate(_strip_id(doc))
        logger.info(
            "Enterprise inquiry created",
            component="PaymentService",
            operation="create_enterprise_inquiry",
            business_id=business_id,
            user_id=user_id,
            enterprise_inquiry_id=record.enterprise_inquiry_id,
            current_plan_code=current_plan.value,
            work_email_domain=_email_domain(record.work_email),
            expected_seats=record.expected_seats,
        )
        return record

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

    def _checkout_key(
        self,
        *,
        business_id: str,
        plan_code: PlanCode,
        billing_cycle: BillingCycle,
        now: datetime,
    ) -> str:
        window_minutes = max(
            min(
                int(self._settings.payment_checkout_idempotency_minutes),
                int(self._settings.payment_order_expiry_minutes),
            ),
            1,
        )
        bucket = int(now.timestamp()) // (window_minutes * 60)
        return (
            f"checkout:{self._settings.razorpay_test_mode}:"
            f"{business_id}:{plan_code.value}:{billing_cycle.value}:{bucket}"
        )

    def _fresh_checkout_key(
        self, base_key: str, *, is_test: bool, now: datetime
    ) -> str:
        """Avoid returning an expired provider order when the base idempotency key is spent."""
        if not self._checkout_repo.find_any_by_key(base_key, is_test=is_test):
            return base_key

        timestamp = int(now.timestamp())
        for attempt in range(1, 6):
            candidate = f"{base_key}:retry:{timestamp}:{attempt}"
            if not self._checkout_repo.find_any_by_key(candidate, is_test=is_test):
                return candidate
        raise ValueError("Unable to allocate checkout idempotency key")

    def _is_reusable_provider_checkout(self, checkout_doc: dict[str, Any]) -> bool:
        """Only reuse checkout intents created for the configured provider key."""
        options = checkout_doc.get("checkout_options") or {}
        order_id = str(
            checkout_doc.get("provider_order_id") or options.get("order_id") or ""
        )
        public_key = str(options.get("key") or "")
        expected_public_key = self._settings.razorpay_key_id
        if not expected_public_key:
            return False
        if public_key != expected_public_key:
            return False
        if not order_id:
            return False
        try:
            order = self._adapter.fetch_order(order_id)
        except Exception:
            return True
        return order.status in {"created", "attempted"} and not (
            order.amount_paid_inr and order.amount_paid_inr > 0
        )

    def _expire_non_provider_checkout(self, checkout_doc: dict[str, Any]) -> None:
        checkout_id = checkout_doc.get("checkout_intent_id")
        if not checkout_id:
            return
        self._checkout_repo.mark_status(
            checkout_id,
            CheckoutIntentStatus.EXPIRED.value,
            fields={"expired_reason": "provider_order_not_reusable"},
        )
