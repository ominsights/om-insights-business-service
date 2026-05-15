"""Subscription and access-grant service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from models.business_mode.enums import GrantType, PlanCode, SubscriptionStatus
from models.business_mode.models import AccessGrant, SubscriptionRecord
from repositories.business_mode.repositories import (
    AccessGrantRepository,
    SubscriptionRepository,
    UsageRepository,
)
from services.business_mode.plan_service import PlanService

VALID_TRANSITIONS = {
    SubscriptionStatus.FREE: {SubscriptionStatus.ACTIVE},
    SubscriptionStatus.ACTIVE: {
        SubscriptionStatus.PAST_DUE,
        SubscriptionStatus.CANCELLED,
        SubscriptionStatus.EXPIRED,
    },
    SubscriptionStatus.PAST_DUE: {
        SubscriptionStatus.ACTIVE,
        SubscriptionStatus.EXPIRED,
    },
    SubscriptionStatus.CANCELLED: {
        SubscriptionStatus.EXPIRED,
        SubscriptionStatus.ACTIVE,
    },
    SubscriptionStatus.EXPIRED: {SubscriptionStatus.ACTIVE, SubscriptionStatus.FREE},
}


class SubscriptionService:
    """Handles subscription records, grants, and downgrade side effects."""

    def __init__(
        self,
        *,
        subscription_repo: SubscriptionRepository,
        grant_repo: AccessGrantRepository,
        usage_repo: UsageRepository,
        plan_service: PlanService,
        context_engine_adapter: Any | None = None,
        mcp_server_adapter: Any | None = None,
    ):
        self._subscription_repo = subscription_repo
        self._grant_repo = grant_repo
        self._usage_repo = usage_repo
        self._plan_service = plan_service
        self._context_engine_adapter = context_engine_adapter
        self._mcp_server_adapter = mcp_server_adapter

    def get_subscription(self, business_id: str) -> SubscriptionRecord:
        doc = self._subscription_repo.find_by_business(business_id)
        if not doc:
            return SubscriptionRecord(business_id=business_id)
        payload = dict(doc)
        payload.pop("_id", None)
        return SubscriptionRecord.model_validate(payload)

    def create_access_grant(
        self,
        *,
        business_id: str,
        grant_type: str | GrantType,
        plan_code: str | PlanCode,
        duration_days: int,
        granted_by: str,
        granted_to_user_id: str | None = None,
        reason: str | None = None,
        starts_at: datetime | None = None,
    ) -> AccessGrant:
        if duration_days <= 0:
            raise ValueError("duration_days must be positive")
        start = starts_at or datetime.now(timezone.utc)
        grant = AccessGrant(
            business_id=business_id,
            grant_type=(
                grant_type
                if isinstance(grant_type, GrantType)
                else GrantType(str(grant_type))
            ),
            plan_code=self._plan_service.normalize_plan_code(plan_code),
            starts_at=start,
            expires_at=start + timedelta(days=duration_days),
            granted_by=granted_by,
            granted_to_user_id=granted_to_user_id,
            reason=reason,
        )
        self._grant_repo.create(grant.model_dump(mode="python"))
        return grant

    def transition_status(
        self,
        *,
        business_id: str,
        new_status: str | SubscriptionStatus,
        updated_by: str | None = None,
        plan_code: str | PlanCode | None = None,
        period_start: datetime | None = None,
        period_end: datetime | None = None,
        grace_ends_at: datetime | None = None,
        provider: str | None = None,
        provider_subscription_id: str | None = None,
        provider_order_id: str | None = None,
        provider_payment_id: str | None = None,
        billing_cycle: str | None = None,
        is_test: bool | None = None,
    ) -> SubscriptionRecord:
        target = (
            new_status
            if isinstance(new_status, SubscriptionStatus)
            else SubscriptionStatus(str(new_status))
        )
        current = self.get_subscription(business_id)
        allowed = VALID_TRANSITIONS.get(current.status, set())
        if target != current.status and target not in allowed:
            raise ValueError(
                f"Invalid subscription transition: {current.status.value} -> {target.value}"
            )
        fields: dict[str, Any] = {
            "status": target.value,
            "created_by": current.created_by or updated_by,
        }
        if plan_code is not None:
            fields["plan_code"] = self._plan_service.normalize_plan_code(
                plan_code
            ).value
        if period_start is not None:
            fields["period_start"] = period_start
        if period_end is not None:
            fields["period_end"] = period_end
        if grace_ends_at is not None:
            fields["grace_ends_at"] = grace_ends_at
        if provider is not None:
            fields["provider"] = provider
        if provider_subscription_id is not None:
            fields["provider_subscription_id"] = provider_subscription_id
        if provider_order_id is not None:
            fields["provider_order_id"] = provider_order_id
        if provider_payment_id is not None:
            fields["provider_payment_id"] = provider_payment_id
        if billing_cycle is not None:
            fields["billing_cycle"] = billing_cycle
        if is_test is not None:
            fields["is_test"] = is_test
        doc = self._subscription_repo.upsert(business_id, fields)
        payload = dict(doc)
        payload.pop("_id", None)
        return SubscriptionRecord.model_validate(payload)

    def handle_downgrade(
        self, business_id: str, target_plan: str | PlanCode = PlanCode.FREE
    ) -> dict[str, int]:
        plan = self._plan_service.get_plan(target_plan)
        matter_limit = int(plan.limits.get("active_matters", 0))
        kb_limit = int(plan.limits.get("kb_entries", 0))
        custom_tool_limit = int(plan.limits.get("custom_tools", 0))
        matters_marked = (
            0
            if matter_limit == -1
            else self._usage_repo.mark_over_limit_matters(business_id, matter_limit)
        )
        kb_deactivated = (
            0
            if kb_limit == -1
            else self._usage_repo.deactivate_over_limit_kb_entries(
                business_id,
                kb_limit,
            )
        )
        custom_tools_disabled = (
            0
            if custom_tool_limit == -1
            else self._usage_repo.deactivate_over_limit_custom_tools(
                business_id, custom_tool_limit
            )
        )
        self._invalidate_capacity_caches(
            business_id,
            kb_changed=kb_deactivated > 0,
            tools_changed=custom_tools_disabled > 0,
            source="SubscriptionService.handle_downgrade",
        )
        return {
            "matters_marked_inactive": matters_marked,
            "kb_entries_deactivated": kb_deactivated,
            "custom_tools_disabled": custom_tools_disabled,
        }

    def handle_paid_activation(
        self, business_id: str, target_plan: str | PlanCode
    ) -> dict[str, int]:
        """Restore system-inactivated resources that now fit under a paid plan.

        Only resources marked inactive by downgrade are restored. User archived
        or deleted resources are intentionally untouched.
        """
        plan = self._plan_service.get_plan(target_plan)
        matter_limit = int(plan.limits.get("active_matters", 0))
        kb_limit = int(plan.limits.get("kb_entries", 0))
        custom_tool_limit = int(plan.limits.get("custom_tools", 0))
        matters_restored = self._usage_repo.restore_over_limit_matters(
            business_id, matter_limit
        )
        kb_restored = self._usage_repo.restore_over_limit_kb_entries(
            business_id, kb_limit
        )
        custom_tools_restored = self._usage_repo.restore_over_limit_custom_tools(
            business_id, custom_tool_limit
        )
        self._invalidate_capacity_caches(
            business_id,
            kb_changed=kb_restored > 0,
            tools_changed=custom_tools_restored > 0,
            source="SubscriptionService.handle_paid_activation",
        )
        return {
            "matters_restored": matters_restored,
            "kb_entries_restored": kb_restored,
            "custom_tools_restored": custom_tools_restored,
        }

    def _invalidate_capacity_caches(
        self,
        business_id: str,
        *,
        kb_changed: bool,
        tools_changed: bool,
        source: str,
    ) -> None:
        if kb_changed and self._context_engine_adapter:
            self._context_engine_adapter.invalidate_cache(business_id, source=source)
        if tools_changed and self._mcp_server_adapter:
            self._mcp_server_adapter.invalidate_tool_cache(business_id, action=source)
