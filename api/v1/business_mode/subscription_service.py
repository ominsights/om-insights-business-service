"""Subscription and access-grant service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .enums import GrantType, PlanCode, SubscriptionStatus
from .models import AccessGrant, SubscriptionRecord
from .plan_service import PlanService
from .repositories import AccessGrantRepository, SubscriptionRepository, UsageRepository


VALID_TRANSITIONS = {
    SubscriptionStatus.FREE: {SubscriptionStatus.ACTIVE},
    SubscriptionStatus.ACTIVE: {SubscriptionStatus.PAST_DUE, SubscriptionStatus.CANCELLED, SubscriptionStatus.EXPIRED},
    SubscriptionStatus.PAST_DUE: {SubscriptionStatus.ACTIVE, SubscriptionStatus.EXPIRED},
    SubscriptionStatus.CANCELLED: {SubscriptionStatus.EXPIRED, SubscriptionStatus.ACTIVE},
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
    ):
        self._subscription_repo = subscription_repo
        self._grant_repo = grant_repo
        self._usage_repo = usage_repo
        self._plan_service = plan_service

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
            grant_type=grant_type if isinstance(grant_type, GrantType) else GrantType(str(grant_type)),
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
        period_end: datetime | None = None,
        grace_ends_at: datetime | None = None,
    ) -> SubscriptionRecord:
        target = new_status if isinstance(new_status, SubscriptionStatus) else SubscriptionStatus(str(new_status))
        current = self.get_subscription(business_id)
        allowed = VALID_TRANSITIONS.get(current.status, set())
        if target != current.status and target not in allowed:
            raise ValueError(f"Invalid subscription transition: {current.status.value} -> {target.value}")
        fields: dict[str, Any] = {"status": target.value, "created_by": current.created_by or updated_by}
        if plan_code is not None:
            fields["plan_code"] = self._plan_service.normalize_plan_code(plan_code).value
        if period_end is not None:
            fields["period_end"] = period_end
        if grace_ends_at is not None:
            fields["grace_ends_at"] = grace_ends_at
        doc = self._subscription_repo.upsert(business_id, fields)
        payload = dict(doc)
        payload.pop("_id", None)
        return SubscriptionRecord.model_validate(payload)

    def handle_downgrade(self, business_id: str, target_plan: str | PlanCode = PlanCode.FREE) -> dict[str, int]:
        plan = self._plan_service.get_plan(target_plan)
        matter_limit = int(plan.limits.get("active_matters", 0))
        kb_limit = int(plan.limits.get("kb_entries", 0))
        matters_marked = 0 if matter_limit == -1 else self._usage_repo.mark_over_limit_matters(business_id, matter_limit)
        kb_deactivated = 0 if kb_limit == -1 else self._usage_repo.deactivate_over_limit_kb_entries(
            business_id,
            kb_limit,
        )
        return {"matters_marked_inactive": matters_marked, "kb_entries_deactivated": kb_deactivated}

