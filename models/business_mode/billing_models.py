"""Billing and payment models for Business Mode."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

from models.business_mode.enums import PlanCode


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class BillingCycle(str, Enum):
    ANNUAL = "annual"
    MONTHLY = "monthly"


class CheckoutIntentStatus(str, Enum):
    CREATED = "created"
    OPENED = "opened"
    CAPTURED = "captured"
    FAILED = "failed"
    EXPIRED = "expired"
    ABANDONED = "abandoned"


class PaymentStatus(str, Enum):
    CREATED = "created"
    CAPTURED = "captured"
    FAILED = "failed"
    REFUNDED = "refunded"
    PARTIALLY_REFUNDED = "partially_refunded"


class InvoiceStatus(str, Enum):
    ISSUED = "issued"
    VOID = "void"


class WebhookEventStatus(str, Enum):
    RECEIVED = "received"
    PROCESSED = "processed"
    FAILED = "failed"
    DUPLICATE = "duplicate"


class PlanChangeRequestType(str, Enum):
    DOWNGRADE = "downgrade"


class PlanChangeRequestStatus(str, Enum):
    PENDING = "pending"
    APPLIED = "applied"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"


class EnterpriseInquiryStatus(str, Enum):
    RECEIVED = "received"
    CONTACTED = "contacted"
    CLOSED = "closed"


class TaxTreatment(str, Enum):
    B2B_GST = "b2b_gst"
    B2C = "b2c"
    UNKNOWN = "unknown"


class CheckoutIntent(BaseModel):
    checkout_intent_id: str = Field(default_factory=lambda: f"checkout_{uuid4().hex}")
    business_id: str
    user_id: str | None = None
    plan_code: PlanCode
    billing_cycle: BillingCycle
    idempotency_key: str
    provider: str = "razorpay"
    provider_order_id: str | None = None
    provider_subscription_id: str | None = None
    provider_checkout_reference: str | None = None
    amount_inr: int = Field(ge=0)
    currency: str = "INR"
    status: CheckoutIntentStatus = CheckoutIntentStatus.CREATED
    is_test: bool = True
    checkout_options: dict[str, Any] = Field(default_factory=dict)
    expires_at: datetime
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    def is_open(self, now: datetime | None = None) -> bool:
        current = now or utc_now()
        return (
            self.status in {CheckoutIntentStatus.CREATED, CheckoutIntentStatus.OPENED}
            and current < self.expires_at
        )


class PaymentRecord(BaseModel):
    payment_id: str = Field(default_factory=lambda: f"payrec_{uuid4().hex}")
    business_id: str
    checkout_intent_id: str | None = None
    plan_code: PlanCode | None = None
    billing_cycle: BillingCycle | None = None
    provider: str = "razorpay"
    provider_payment_id: str | None = None
    provider_order_id: str | None = None
    provider_subscription_id: str | None = None
    provider_invoice_id: str | None = None
    amount_inr: int = Field(default=0, ge=0)
    currency: str = "INR"
    status: PaymentStatus = PaymentStatus.CREATED
    captured_at: datetime | None = None
    failure_code: str | None = None
    failure_reason: str | None = None
    refund_status: str | None = None
    refund_amount_inr: int | None = None
    provider_refund_id: str | None = None
    refunded_at: datetime | None = None
    refund_reason: str | None = None
    credit_applied_inr: int | None = None
    upgraded_from_plan: PlanCode | None = None
    is_test: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class BillingProfile(BaseModel):
    business_id: str
    legal_name: str | None = None
    gstin: str | None = None
    billing_state_code: str | None = None
    billing_address: str | None = None
    invoice_email: str | None = None
    tax_treatment: TaxTreatment = TaxTreatment.UNKNOWN
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("gstin", mode="before")
    @classmethod
    def normalize_gstin(cls, value: Any) -> str | None:
        if value is None or value == "":
            return None
        normalized = str(value).strip().upper()
        pattern = r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$"
        if not re.match(pattern, normalized):
            raise ValueError("Invalid GSTIN format")
        return normalized

    @field_validator("billing_state_code", mode="before")
    @classmethod
    def normalize_state_code(cls, value: Any) -> str | None:
        if value is None or value == "":
            return None
        code = str(value).strip()
        if not re.match(r"^[0-9]{2}$", code):
            raise ValueError("billing_state_code must be a two-digit GST state code")
        return code

    def with_derived_tax_fields(self) -> "BillingProfile":
        if self.gstin:
            return self.model_copy(
                update={
                    "billing_state_code": self.gstin[:2],
                    "tax_treatment": TaxTreatment.B2B_GST,
                }
            )
        if self.tax_treatment == TaxTreatment.UNKNOWN:
            return self.model_copy(update={"tax_treatment": TaxTreatment.B2C})
        return self


class InvoiceRecord(BaseModel):
    invoice_id: str = Field(default_factory=lambda: f"inv_{uuid4().hex}")
    business_id: str
    payment_id: str
    checkout_intent_id: str | None = None
    plan_code: PlanCode
    billing_cycle: BillingCycle
    amount_inr: int = Field(ge=0)
    currency: str = "INR"
    tax_amount_inr: int | None = None
    tax_breakdown: dict[str, Any] | None = None
    gstin: str | None = None
    billing_state_code: str | None = None
    tax_treatment: TaxTreatment = TaxTreatment.UNKNOWN
    provider_invoice_id: str | None = None
    status: InvoiceStatus = InvoiceStatus.ISSUED
    issued_at: datetime = Field(default_factory=utc_now)
    is_test: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class WebhookEventRecord(BaseModel):
    webhook_event_id: str = Field(default_factory=lambda: f"webhook_{uuid4().hex}")
    provider_event_id: str
    event_type: str
    provider: str = "razorpay"
    is_test: bool = True
    status: WebhookEventStatus = WebhookEventStatus.RECEIVED
    provider_payment_id: str | None = None
    provider_order_id: str | None = None
    provider_subscription_id: str | None = None
    payload_metadata: dict[str, Any] = Field(default_factory=dict)
    error_details: str | None = None
    duration_ms: int | None = None
    received_at: datetime = Field(default_factory=utc_now)
    processed_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class PlanChangeRequest(BaseModel):
    plan_change_request_id: str = Field(
        default_factory=lambda: f"planreq_{uuid4().hex}"
    )
    business_id: str
    user_id: str | None = None
    request_type: PlanChangeRequestType = PlanChangeRequestType.DOWNGRADE
    current_plan_code: PlanCode
    target_plan_code: PlanCode
    status: PlanChangeRequestStatus = PlanChangeRequestStatus.PENDING
    effective_at: datetime | None = None
    requested_at: datetime = Field(default_factory=utc_now)
    handled_at: datetime | None = None
    note: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class EnterpriseInquiryRecord(BaseModel):
    enterprise_inquiry_id: str = Field(
        default_factory=lambda: f"enterprise_{uuid4().hex}"
    )
    business_id: str
    user_id: str | None = None
    current_plan_code: PlanCode | None = None
    contact_name: str
    work_email: str
    phone: str | None = None
    firm_name: str | None = None
    expected_seats: int | None = Field(default=None, ge=1, le=10000)
    message: str | None = None
    status: EnterpriseInquiryStatus = EnterpriseInquiryStatus.RECEIVED
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class CreateCheckoutRequest(BaseModel):
    plan_code: PlanCode
    billing_cycle: BillingCycle = BillingCycle.ANNUAL


class ConfirmCheckoutRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


class CreateDowngradeRequest(BaseModel):
    target_plan_code: PlanCode


class EnterpriseInquiryRequest(BaseModel):
    contact_name: str = Field(min_length=2, max_length=120)
    work_email: str = Field(min_length=5, max_length=160)
    phone: str | None = Field(default=None, max_length=32)
    firm_name: str | None = Field(default=None, max_length=160)
    expected_seats: int | None = Field(default=None, ge=1, le=10000)
    message: str | None = Field(default=None, max_length=1200)

    @field_validator(
        "contact_name", "work_email", "phone", "firm_name", "message", mode="before"
    )
    @classmethod
    def strip_optional_text(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @field_validator("work_email")
    @classmethod
    def validate_work_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", normalized):
            raise ValueError("Enter a valid work email")
        return normalized

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = re.sub(r"[\s\-()]", "", value)
        if not re.match(r"^\+?[0-9]{8,15}$", normalized):
            raise ValueError("Enter a valid phone number")
        return normalized


class BillingProfileRequest(BaseModel):
    legal_name: str | None = None
    gstin: str | None = None
    billing_state_code: str | None = None
    billing_address: str | None = None
    invoice_email: str | None = None
