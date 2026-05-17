from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from adapters.payments.payment_adapters import (
    AnnualOrderRequest,
    MonthlySubscriptionRequest,
    ProviderCapabilities,
    ProviderCheckout,
    ProviderOrderDetails,
    ProviderPaymentDetails,
    ProviderRefund,
    RefundRequest,
)
from adapters.payments.razorpay_webhooks import RazorpayWebhookMixin


class FakePlanRepo:
    def __init__(self, docs: list[dict[str, Any]] | None = None):
        self.docs = docs or []

    def list_active(self):
        return list(self.docs)

    def find_by_code(self, plan_code: str):
        return next((doc for doc in self.docs if doc.get("plan_code") == plan_code), None)


class FakeSubscriptionRepo:
    def __init__(self, doc: dict[str, Any] | None = None):
        self.doc = doc

    def find_by_business(self, business_id: str):
        return dict(self.doc) if self.doc and self.doc.get("business_id") == business_id else None

    def upsert(self, business_id: str, fields: dict[str, Any]):
        now = datetime.now(timezone.utc)
        self.doc = {
            **(self.doc or {"business_id": business_id, "created_at": now}),
            **fields,
            "updated_at": now,
        }
        return dict(self.doc)


class FakeGrantRepo:
    def __init__(self, grants: list[dict[str, Any]] | None = None):
        self.grants = grants or []

    def find_active(self, business_id: str, *, user_id=None, now=None):
        current = now or datetime.now(timezone.utc)
        return [
            grant
            for grant in self.grants
            if grant["business_id"] == business_id
            and grant["starts_at"] <= current < grant["expires_at"]
            and grant.get("revoked_at") is None
            and (grant.get("granted_to_user_id") in {None, user_id})
        ]

    def create(self, grant: dict[str, Any]):
        self.grants.append(grant)
        return grant


class FakeUsageRepo:
    """In-memory stand-in for the split usage and resource-count repositories.

    Production now separates immutable usage events, usage summaries, and
    durable resource counts. Most Billing Entitlements tests only need one small
    object, so this fake intentionally implements all three contracts while
    keeping the production repositories split.
    """

    def __init__(self):
        self.events = []
        self.summaries = {}
        self.active_matters = 0
        self.custom_tools = 0
        self.custom_tools_enabled = None
        self.kb_entries = 0
        self.linked_docs = 0
        self.document_count = 0
        self.storage_bytes = 0
        self.marked = 0
        self.kb_deactivated = 0
        self.custom_tools_disabled = 0
        self.resource_counts = {}
        self.resource_event_keys = set()
        self.usage_idempotency_keys = set()

    def insert_once(self, event):
        usage_idempotency_key = event.get("usage_idempotency_key")
        if usage_idempotency_key:
            if usage_idempotency_key in self.usage_idempotency_keys:
                return False
            self.usage_idempotency_keys.add(usage_idempotency_key)
        self.events.append(event)
        return True

    def increment_for_event(self, event):
        key = (event["business_id"], event["cycle_key"])
        summary = self.summaries.setdefault(
            key,
            {
                "business_id": event["business_id"],
                "cycle_key": event["cycle_key"],
                "counters": {},
                "cost_units": {},
            },
        )
        action = event["action_key"].value if hasattr(event["action_key"], "value") else event["action_key"]
        summary["counters"][action] = summary["counters"].get(action, 0) + 1
        summary["cost_units"][action] = summary["cost_units"].get(action, 0) + event["cost_units"]
        return summary

    def insert_event_and_increment(self, event):
        if self.insert_once(event):
            return self.increment_for_event(event)
        return self.summaries.get((event["business_id"], event["cycle_key"]), {})

    def get_summary(self, business_id: str, cycle_key: str):
        return self.summaries.get((business_id, cycle_key))

    def count_active_matters(self, business_id: str):
        return self.resource_counts.get((business_id, "active_matters"), self.active_matters)

    def count_linked_matter_documents(self, business_id: str):
        return self.resource_counts.get(
            (business_id, "linked_documents"),
            self.linked_docs or self.document_count,
        )

    def matter_usage(self, business_id: str):
        return {
            "active_matters": self.count_active_matters(business_id),
            "linked_documents": self.count_linked_matter_documents(business_id),
        }

    def document_usage(self, business_id: str):
        return {
            "count": self.count_linked_matter_documents(business_id),
            "bytes": self.resource_counts.get((business_id, "storage_bytes"), self.storage_bytes),
        }

    def count_kb_entries(self, business_id: str):
        return self.resource_counts.get((business_id, "kb_entries"), self.kb_entries)

    def count_custom_tools(self, business_id: str):
        return self.resource_counts.get((business_id, "custom_tools"), self.custom_tools)

    def get_resource_count(self, business_id: str, resource: str):
        return self.resource_counts.get((business_id, resource))

    def set_resource_count(self, *, business_id: str, resource: str, count: int, source: str):
        self.resource_counts[(business_id, resource)] = max(int(count), 0)
        return {
            "business_id": business_id,
            "resource": resource,
            "count": self.resource_counts[(business_id, resource)],
            "source": source,
        }

    def record_resource_delta(self, *, business_id, resource, delta, source, idempotency_key, metadata=None):
        if idempotency_key in self.resource_event_keys:
            return {
                "business_id": business_id,
                "resource": resource,
                "count": self.resource_counts.get((business_id, resource), 0),
                "source": source,
            }
        self.resource_event_keys.add(idempotency_key)
        current = self.resource_counts.get((business_id, resource), 0)
        self.resource_counts[(business_id, resource)] = max(current + int(delta), 0)
        return {
            "business_id": business_id,
            "resource": resource,
            "count": self.resource_counts[(business_id, resource)],
            "source": source,
        }

    def mark_over_limit_matters(self, business_id: str, keep_limit: int):
        self.marked = max(self.active_matters - keep_limit, 0)
        return self.marked

    def deactivate_over_limit_kb_entries(self, business_id: str, keep_limit: int):
        self.kb_deactivated = max(self.kb_entries - keep_limit, 0)
        return self.kb_deactivated

    def deactivate_over_limit_custom_tools(self, business_id: str, keep_limit: int):
        enabled = self.custom_tools if self.custom_tools_enabled is None else self.custom_tools_enabled
        disabled = max(enabled - keep_limit, 0)
        self.custom_tools_enabled = max(enabled - disabled, 0)
        self.custom_tools_disabled += disabled
        return disabled

    def restore_over_limit_matters(self, business_id: str, target_limit: int):
        if target_limit == -1:
            restored = self.marked
        else:
            restored = min(self.marked, max(target_limit - self.active_matters, 0))
        self.marked = max(self.marked - restored, 0)
        return restored

    def restore_over_limit_kb_entries(self, business_id: str, target_limit: int):
        if target_limit == -1:
            restored = self.kb_deactivated
        else:
            restored = min(self.kb_deactivated, max(target_limit - self.kb_entries, 0))
        self.kb_deactivated = max(self.kb_deactivated - restored, 0)
        return restored

    def restore_over_limit_custom_tools(self, business_id: str, target_limit: int):
        enabled = self.custom_tools if self.custom_tools_enabled is None else self.custom_tools_enabled
        if target_limit == -1:
            restored = self.custom_tools_disabled
        else:
            restored = min(self.custom_tools_disabled, max(target_limit - enabled, 0))
        self.custom_tools_enabled = enabled + restored
        self.custom_tools_disabled = max(self.custom_tools_disabled - restored, 0)
        return restored


class FakeCapacityEnforcementService:
    """Capacity handler facade for tests that assert downgrade side effects."""

    def __init__(self, repo: FakeUsageRepo):
        self._repo = repo

    def enforce_limits(self, business_id: str, limits: dict[str, Any]) -> dict[str, int]:
        return {
            "active_matters": self._enforce(
                business_id,
                limits,
                "active_matters",
                self._repo.mark_over_limit_matters,
            ),
            "kb_entries": self._enforce(
                business_id,
                limits,
                "kb_entries",
                self._repo.deactivate_over_limit_kb_entries,
            ),
            "custom_tools": self._enforce(
                business_id,
                limits,
                "custom_tools",
                self._repo.deactivate_over_limit_custom_tools,
            ),
        }

    def restore_limits(self, business_id: str, limits: dict[str, Any]) -> dict[str, int]:
        return {
            "active_matters": self._repo.restore_over_limit_matters(business_id, int(limits.get("active_matters", -1))),
            "kb_entries": self._repo.restore_over_limit_kb_entries(business_id, int(limits.get("kb_entries", -1))),
            "custom_tools": self._repo.restore_over_limit_custom_tools(
                business_id, int(limits.get("custom_tools", -1))
            ),
        }

    def _enforce(self, business_id: str, limits, resource: str, fn) -> int:
        limit = int(limits.get(resource, -1))
        return 0 if limit == -1 else fn(business_id, limit)


class FakeRateLimitRepo:
    def __init__(self):
        self.windows = {}
        self.window_idempotency_keys = {}

    def increment_window(
        self,
        *,
        window_key,
        business_id,
        user_id,
        scope,
        window_start,
        expires_at,
        idempotency_key=None,
    ):
        if idempotency_key:
            seen = self.window_idempotency_keys.setdefault(window_key, set())
            if idempotency_key in seen:
                return self.windows.get(window_key, 0)
            seen.add(idempotency_key)
        self.windows[window_key] = self.windows.get(window_key, 0) + 1
        return self.windows[window_key]


class UnitRazorpayAdapter(RazorpayWebhookMixin):
    """Deterministic Razorpay test double kept outside production packages."""

    def __init__(
        self,
        *,
        key_id: str | None = None,
        key_secret: str | None = None,
        webhook_secret: str | None = "unit_test_webhook_secret",
        is_test_mode: bool = True,
        checkout_expiry_minutes: int = 30,
    ):
        super().__init__(
            key_id=key_id or "rzp_test_unit",
            key_secret=key_secret,
            webhook_secret=webhook_secret,
            is_test_mode=is_test_mode,
            checkout_expiry_minutes=checkout_expiry_minutes,
        )
        self.orders: dict[str, dict[str, Any]] = {}
        self.payments: dict[str, ProviderPaymentDetails] = {}

    def create_annual_order(self, request: AnnualOrderRequest) -> ProviderCheckout:
        current = datetime.now(timezone.utc)
        expires_at = min(
            request.expires_at,
            current + timedelta(minutes=self.checkout_expiry_minutes),
        )
        provider_order_id = f"order_unit_{uuid4().hex}"
        self.orders[provider_order_id] = {
            "amount_inr": request.amount_inr,
            "amount_paid_inr": 0,
            "currency": request.currency,
            "expires_at": expires_at,
            "status": "created",
        }
        return ProviderCheckout(
            provider="razorpay",
            provider_order_id=provider_order_id,
            provider_subscription_id=None,
            provider_checkout_reference=provider_order_id,
            amount_inr=request.amount_inr,
            currency=request.currency,
            expires_at=expires_at,
            checkout_options={
                "key": self.key_id,
                "amount": request.amount_inr * 100,
                "currency": request.currency,
                "order_id": provider_order_id,
                "name": "OmInsights",
                "description": f"{request.plan_code.title()} annual plan",
                "prefill": {},
                "theme": {"color": "#1f6f8b"},
                "test_mode": self.is_test_mode,
            },
        )

    def record_payment(
        self,
        *,
        provider_payment_id: str,
        provider_order_id: str,
        amount_inr: int | None = None,
        currency: str = "INR",
        status: str = "captured",
    ) -> ProviderPaymentDetails:
        order = self.orders.get(provider_order_id, {})
        details = ProviderPaymentDetails(
            provider_payment_id=provider_payment_id,
            provider_order_id=provider_order_id,
            amount_inr=(amount_inr if amount_inr is not None else order.get("amount_inr")),
            currency=currency,
            status=status,
            is_test=self.is_test_mode,
            captured_at=datetime.now(timezone.utc) if status == "captured" else None,
            method="unit",
            payload_metadata={"provider": "razorpay", "status": status},
        )
        self.payments[provider_payment_id] = details
        if provider_order_id in self.orders and status == "captured":
            self.orders[provider_order_id]["status"] = "paid"
            self.orders[provider_order_id]["amount_paid_inr"] = details.amount_inr
        return details

    def fetch_order(self, provider_order_id: str) -> ProviderOrderDetails:
        if provider_order_id not in self.orders:
            raise ValueError("Payment provider error: order not found")
        order = self.orders[provider_order_id]
        return ProviderOrderDetails(
            provider_order_id=provider_order_id,
            amount_inr=order.get("amount_inr"),
            amount_paid_inr=order.get("amount_paid_inr", 0),
            currency=order.get("currency", "INR"),
            status=order.get("status", "created"),
            is_test=self.is_test_mode,
            payload_metadata={
                "provider": "razorpay",
                "status": order.get("status", "created"),
            },
        )

    def fetch_payment(self, provider_payment_id: str) -> ProviderPaymentDetails:
        if provider_payment_id not in self.payments:
            raise ValueError("Payment provider error: payment not found")
        return self.payments[provider_payment_id]

    def create_monthly_subscription(self, request: MonthlySubscriptionRequest) -> ProviderCheckout:
        raise NotImplementedError("Monthly subscriptions are not enabled in the MVP adapter")

    def refund_payment(self, request: RefundRequest) -> ProviderRefund:
        return ProviderRefund(
            provider_refund_id=f"rfnd_unit_{uuid4().hex}",
            provider_payment_id=request.provider_payment_id,
            amount_inr=request.amount_inr,
            status="processed",
        )

    def capabilities(self, provider_subscription_id: str | None = None) -> ProviderCapabilities:
        del provider_subscription_id
        return ProviderCapabilities(annual_orders=True, monthly_subscriptions=False, refunds=False)
