"""Pydantic models for Business Mode."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

from models.business_mode.enums import (
    ActionKey,
    GrantType,
    PlanCode,
    SubscriptionStatus,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(value: Any) -> Any:
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _normalize_action_counter_key(value: Any) -> str:
    raw = value.value if isinstance(value, ActionKey) else str(value)
    if raw.startswith("ActionKey."):
        raw = raw.split(".", 1)[1]
    for action in ActionKey:
        if raw == action.value or raw.lower() == action.name.lower():
            return action.value
    return raw


def _merge_counter_value(target: dict[str, int], key: Any, value: Any) -> None:
    normalized_key = _normalize_action_counter_key(key)
    try:
        amount = int(value or 0)
    except (TypeError, ValueError):
        amount = 0
    target[normalized_key] = target.get(normalized_key, 0) + amount


def _normalize_action_counters(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}

    normalized: dict[str, int] = {}
    for key, amount in value.items():
        if str(key) == "ActionKey" and isinstance(amount, dict):
            for nested_key, nested_amount in amount.items():
                _merge_counter_value(normalized, nested_key, nested_amount)
            continue
        _merge_counter_value(normalized, key, amount)
    return normalized


class PlanConfig(BaseModel):
    plan_code: PlanCode
    display_name: str
    price_monthly_inr: int | None = None
    price_annual_inr: int | None = None
    limits: dict[str, int | bool] = Field(default_factory=dict)
    rate_limits: dict[str, int] = Field(default_factory=dict)
    action_keys: list[ActionKey] = Field(default_factory=list)
    cost_unit_weights: dict[str, int] = Field(default_factory=dict)
    usage_labels: dict[str, str] = Field(default_factory=dict)
    usage_upgrade_labels: dict[str, str] = Field(default_factory=dict)
    limit_labels: dict[str, str] = Field(default_factory=dict)
    limit_display_keys: list[str] = Field(default_factory=list)
    plan_promise: str | None = None
    sort_order: int = 0
    self_serve_checkout_enabled: bool = False
    is_active: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class SubscriptionRecord(BaseModel):
    business_id: str
    plan_code: PlanCode = PlanCode.FREE
    status: SubscriptionStatus = SubscriptionStatus.FREE
    period_start: datetime | None = None
    period_end: datetime | None = None
    grace_ends_at: datetime | None = None
    created_by: str | None = None
    seats: int = 1
    provider: str | None = None
    provider_subscription_id: str | None = None
    provider_order_id: str | None = None
    provider_payment_id: str | None = None
    billing_cycle: str | None = None
    is_test: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    _normalize_datetimes = field_validator(
        "period_start",
        "period_end",
        "grace_ends_at",
        "created_at",
        "updated_at",
        mode="before",
    )(_ensure_utc)

    def is_usable(self, now: datetime | None = None) -> bool:
        current = now or utc_now()
        if self.status == SubscriptionStatus.ACTIVE:
            return not self.period_end or current < self.period_end
        if self.status == SubscriptionStatus.PAST_DUE:
            return bool(self.grace_ends_at and current < self.grace_ends_at)
        if self.status == SubscriptionStatus.CANCELLED:
            return bool(self.period_end and current < self.period_end)
        return False


class AccessGrant(BaseModel):
    grant_id: str = Field(default_factory=lambda: f"grant_{uuid4().hex}")
    business_id: str
    grant_type: GrantType
    plan_code: PlanCode
    starts_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime
    granted_by: str
    granted_to_user_id: str | None = None
    reason: str | None = None
    revoked_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    _normalize_datetimes = field_validator(
        "starts_at",
        "expires_at",
        "revoked_at",
        "created_at",
        "updated_at",
        mode="before",
    )(_ensure_utc)

    @model_validator(mode="after")
    def validate_window(self) -> "AccessGrant":
        if self.expires_at <= self.starts_at:
            raise ValueError("expires_at must be after starts_at")
        return self

    def is_active(self, now: datetime | None = None) -> bool:
        current = now or utc_now()
        return self.revoked_at is None and self.starts_at <= current < self.expires_at


class UsageEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: f"usage_{uuid4().hex}")
    business_id: str
    user_id: str | None = None
    action_key: ActionKey
    cost_units: int = Field(ge=0)
    cycle_key: str
    occurred_at: datetime = Field(default_factory=utc_now)
    metadata: dict[str, Any] = Field(default_factory=dict)


class UsageSummary(BaseModel):
    business_id: str
    cycle_key: str
    counters: dict[str, int] = Field(default_factory=dict)
    cost_units: dict[str, int] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("counters", "cost_units", mode="before")
    @classmethod
    def normalize_counter_shapes(cls, value: Any) -> dict[str, int]:
        return _normalize_action_counters(value)


class UsageLimit(BaseModel):
    used: int = 0
    limit: int = 0
    remaining: int | None = 0
    cycle_key: str | None = None
    cycle_scope: str | None = None
    reset_label: str | None = None
    is_exceeded: bool = False

    @field_validator("remaining")
    @classmethod
    def allow_unlimited(cls, value: int | None) -> int | None:
        return value


class EntitlementSnapshot(BaseModel):
    business_id: str
    effective_plan: PlanCode
    status: SubscriptionStatus
    limits: dict[str, int | bool] = Field(default_factory=dict)
    usage: dict[str, UsageLimit] = Field(default_factory=dict)
    active_grant: AccessGrant | None = None
    subscription: SubscriptionRecord | None = None
    user_role: str = "owner"


class EntitlementDecision(BaseModel):
    allowed: bool
    action_key: ActionKey
    reason: str
    current_plan: PlanCode
    recommended_plan: PlanCode | None = None
    used: int = 0
    limit: int = 0
    cycle_key: str | None = None

    def denial_detail(self) -> dict[str, Any]:
        return {
            "code": "ENTITLEMENT_LIMIT_REACHED",
            "message": self.reason,
            "action": self.action_key.value,
            "current_plan": self.current_plan.value,
            "recommended_plan": (
                self.recommended_plan.value if self.recommended_plan else None
            ),
            "usage": {"used": self.used, "limit": self.limit},
        }


class RateLimitDecision(BaseModel):
    allowed: bool
    scope: str
    limit: int
    used: int
    retry_after_seconds: int
    current_plan: PlanCode

    def denial_detail(self) -> dict[str, Any]:
        return {
            "code": "RATE_LIMIT_REACHED",
            "message": "Too many requests in a short time. Please wait a moment and try again.",
            "scope": self.scope,
            "current_plan": self.current_plan.value,
            "rate_limit": {
                "used": self.used,
                "limit": self.limit,
                "retry_after_seconds": self.retry_after_seconds,
            },
        }
