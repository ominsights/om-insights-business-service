"""Billing Entitlements payment checkout methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.billing_entitlements.payments.dependencies import *


class PaymentCheckoutMixin:
    """Internal service slice mixed into the public facade."""

    def create_checkout(
        self,
        *,
        business_id: str,
        user_id: str | None,
        plan_code: str | PlanCode,
        billing_cycle: str | BillingCycle = BillingCycle.ANNUAL,
        current_plan_code: str | PlanCode | None = PlanCode.FREE,
    ) -> CheckoutIntent:
        cycle = billing_cycle if isinstance(billing_cycle, BillingCycle) else BillingCycle(str(billing_cycle))
        if cycle != BillingCycle.ANNUAL:
            raise ValueError("Monthly checkout is not enabled yet")
        plan = self._plan_service.get_plan(plan_code)
        if not plan.self_serve_checkout_enabled:
            raise ValueError("This plan is not available for self-serve checkout")
        current_plan = self._plan_service.normalize_plan_code(current_plan_code)
        if self._plan_service.plan_rank(current_plan) >= self._plan_service.plan_rank(plan.plan_code):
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
        expires_at = current + timedelta(minutes=max(int(self._settings.payment_order_expiry_minutes), 1))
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

    def _fresh_checkout_key(self, base_key: str, *, is_test: bool, now: datetime) -> str:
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
        order_id = str(checkout_doc.get("provider_order_id") or options.get("order_id") or "")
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
        except Exception as exc:
            logger.warning(
                "Payment checkout provider order lookup failed; reusing local intent",
                component="PaymentService",
                operation="create_checkout",
                checkout_intent_id=checkout_doc.get("checkout_intent_id"),
                provider_order_id=order_id,
                is_test=self._settings.razorpay_test_mode,
                error_type=exc.__class__.__name__,
            )
            return True
        return order.status in {"created", "attempted"} and not (order.amount_paid_inr and order.amount_paid_inr > 0)

    def _expire_non_provider_checkout(self, checkout_doc: dict[str, Any]) -> None:
        checkout_id = checkout_doc.get("checkout_intent_id")
        if not checkout_id:
            return
        self._checkout_repo.mark_status(
            checkout_id,
            CheckoutIntentStatus.EXPIRED.value,
            fields={"expired_reason": "provider_order_not_reusable"},
        )
