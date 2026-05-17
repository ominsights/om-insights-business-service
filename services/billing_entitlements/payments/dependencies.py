"""Payment use cases for Billing Entitlements billing."""
# ruff: noqa: F401

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from time import perf_counter
from typing import Any

from shared_layer.logging import StructuredLogger

from config.settings import Settings
from models.billing_entitlements.billing_models import (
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
from models.billing_entitlements.enums import PlanCode, SubscriptionStatus
from repositories.billing_entitlements import (
    BillingProfileRepository,
    CheckoutIntentRepository,
    EnterpriseInquiryRepository,
    InvoiceRecordRepository,
    PaymentRecordRepository,
    PlanChangeRequestRepository,
    WebhookEventRepository,
)
from services.billing_entitlements.payments.ports import (
    AnnualOrderRequest,
    PaymentProviderAdapter,
    ProviderWebhookEvent,
)
from services.billing_entitlements.plan_service import PlanService
from services.billing_entitlements.subscription_service import SubscriptionService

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


# Internal workflow slices intentionally import private helpers from here.
__all__ = [name for name in globals() if not name.startswith("__")]
