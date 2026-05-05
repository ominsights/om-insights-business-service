"""Business Mode entitlement decisions."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from .config import ACTION_LIMIT_FIELD, PLAN_ORDER
from .enums import ActionKey, PlanCode, SubscriptionStatus
from .models import (
    AccessGrant,
    EntitlementDecision,
    EntitlementSnapshot,
    SubscriptionRecord,
    UsageLimit,
)
from .plan_service import PlanService
from .repositories import AccessGrantRepository, SubscriptionRepository, UsageRepository
from .usage_service import UsageService


_SNAPSHOT_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="business-mode-snapshot")


class EntitlementService:
    """Resolves effective plan and answers can/cannot decisions."""

    def __init__(
        self,
        *,
        plan_service: PlanService,
        usage_service: UsageService,
        usage_repo: UsageRepository,
        subscription_repo: SubscriptionRepository,
        grant_repo: AccessGrantRepository,
        business_repo: Any | None = None,
    ):
        self._plan_service = plan_service
        self._usage_service = usage_service
        self._usage_repo = usage_repo
        self._subscription_repo = subscription_repo
        self._grant_repo = grant_repo
        self._business_repo = business_repo

    def resolve_effective_plan(
        self,
        business_id: str,
        *,
        user_id: str | None = None,
        legacy_plan: str | None = None,
        now: datetime | None = None,
    ) -> tuple[PlanCode, SubscriptionStatus, SubscriptionRecord | None, AccessGrant | None]:
        current = now or datetime.now(timezone.utc)
        grants = [
            AccessGrant.model_validate(self._strip_id(doc))
            for doc in self._grant_repo.find_active(business_id, user_id=user_id, now=current)
        ]
        if grants:
            grant = sorted(
                grants,
                key=lambda item: (PLAN_ORDER[item.plan_code.value], item.expires_at),
                reverse=True,
            )[0]
            return grant.plan_code, SubscriptionStatus.ACTIVE, None, grant

        sub_doc = self._subscription_repo.find_by_business(business_id)
        subscription = SubscriptionRecord.model_validate(self._strip_id(sub_doc)) if sub_doc else None
        if subscription and subscription.is_usable(current):
            return subscription.plan_code, subscription.status, subscription, None

        fallback = legacy_plan or self._legacy_plan_for_business(business_id)
        fallback_code = self._plan_service.normalize_plan_code(fallback)
        if fallback_code in {PlanCode.PROFESSIONAL, PlanCode.CHAMBERS, PlanCode.ENTERPRISE}:
            return fallback_code, SubscriptionStatus.ACTIVE, subscription, None
        return PlanCode.FREE, SubscriptionStatus.FREE, subscription, None

    def can_perform(
        self,
        *,
        business_id: str,
        action_key: str | ActionKey,
        user_id: str | None = None,
        user_role: str = "owner",
        metadata: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> EntitlementDecision:
        del user_role
        try:
            action = action_key if isinstance(action_key, ActionKey) else ActionKey(str(action_key))
        except ValueError:
            return self._deny_unknown(str(action_key))

        plan_code, _, _, _ = self.resolve_effective_plan(business_id, user_id=user_id, now=now)
        plan = self._plan_service.get_plan(plan_code)
        limit_key = self._limit_key_for(action, plan_code)
        used, cycle_key = self._used_for_action(business_id, action, plan_code, metadata or {}, now)
        if cycle_key == "storage_bytes":
            limit_key = "storage_bytes"
        limit_value = plan.limits.get(limit_key, 0)
        limit = int(limit_value) if isinstance(limit_value, int) else 0

        if limit == -1 or used < limit:
            return EntitlementDecision(
                allowed=True,
                action_key=action,
                reason="Allowed",
                current_plan=plan_code,
                used=used,
                limit=limit,
                cycle_key=cycle_key,
            )

        recommended = self._plan_service.recommended_plan_for(
            self._recommendation_limit_key(action, limit_key),
            plan_code,
        )
        display = self._plan_service.get_plan(plan_code).display_name
        message = self._denial_message(action, display, limit, limit_key, recommended)
        return EntitlementDecision(
            allowed=False,
            action_key=action,
            reason=message,
            current_plan=plan_code,
            recommended_plan=recommended,
            used=used,
            limit=limit,
            cycle_key=cycle_key,
        )

    def get_snapshot(
        self,
        business_id: str,
        *,
        user_id: str | None = None,
        user_role: str = "owner",
        now: datetime | None = None,
    ) -> EntitlementSnapshot:
        current = now or datetime.now(timezone.utc)
        plan_code, status, subscription, grant = self.resolve_effective_plan(
            business_id,
            user_id=user_id,
            now=current,
        )
        plan = self._plan_service.get_plan(plan_code)
        futures = {
            "matter_usage": _SNAPSHOT_EXECUTOR.submit(self._usage_repo.matter_usage, business_id),
            "document_usage": _SNAPSHOT_EXECUTOR.submit(self._usage_repo.document_usage, business_id),
            "kb_entries": _SNAPSHOT_EXECUTOR.submit(self._usage_repo.count_kb_entries, business_id),
            "custom_tools": _SNAPSHOT_EXECUTOR.submit(self._usage_repo.count_custom_tools, business_id),
            "ai_actions": _SNAPSHOT_EXECUTOR.submit(
                self._action_limit,
                business_id,
                ActionKey.QUERY,
                plan_code,
                plan,
                current,
            ),
            "hearing_packets": _SNAPSHOT_EXECUTOR.submit(
                self._action_limit,
                business_id,
                ActionKey.GENERATE_HEARING_PACKET,
                plan_code,
                plan,
                current,
            ),
            "ai_exports": _SNAPSHOT_EXECUTOR.submit(
                self._action_limit,
                business_id,
                ActionKey.EXPORT_MATTER_PACKET,
                plan_code,
                plan,
                current,
            ),
        }
        matter_usage = futures["matter_usage"].result()
        document_usage = futures["document_usage"].result()
        usage = {
            "active_matters": self._limit("active_matters", matter_usage["active_matters"], plan),
            "ai_actions": futures["ai_actions"].result(),
            "hearing_packets": futures["hearing_packets"].result(),
            "ai_exports": futures["ai_exports"].result(),
            "storage_bytes": self._limit(
                "storage_bytes",
                document_usage["bytes"],
                plan,
            ),
            "linked_documents": self._limit(
                "linked_documents",
                matter_usage["linked_documents"],
                plan,
            ),
            "kb_entries": self._limit("kb_entries", futures["kb_entries"].result(), plan),
            "custom_tools": self._limit("custom_tools", futures["custom_tools"].result(), plan),
        }
        return EntitlementSnapshot(
            business_id=business_id,
            effective_plan=plan_code,
            status=status,
            limits=plan.limits,
            usage=usage,
            active_grant=grant,
            subscription=subscription,
            user_role=user_role,
        )

    def _used_for_action(
        self,
        business_id: str,
        action: ActionKey,
        plan_code: PlanCode,
        metadata: dict[str, Any],
        now: datetime | None,
    ) -> tuple[int, str | None]:
        if action == ActionKey.CREATE_LEGAL_MATTER:
            return self._usage_repo.count_active_matters(business_id), None
        if action == ActionKey.PUBLISH_CUSTOM_TOOL:
            return self._usage_repo.count_custom_tools(business_id), None
        if action == ActionKey.CREATE_KB_ENTRY:
            return self._usage_repo.count_kb_entries(business_id), None
        if action == ActionKey.LINK_MATTER_DOCUMENT:
            return self._usage_repo.count_linked_matter_documents(business_id), None
        if action == ActionKey.UPLOAD_DOCUMENT:
            doc_usage = self._usage_repo.document_usage(business_id)
            upload_size = int(metadata.get("upload_size_bytes") or 0)
            storage_limit = self._plan_service.get_plan(plan_code).limits.get("storage_bytes", 0)
            if isinstance(storage_limit, int) and storage_limit != -1 and doc_usage["bytes"] + upload_size > storage_limit:
                return doc_usage["bytes"] + upload_size, "storage_bytes"
            return doc_usage["count"], None
        return self._usage_service.get_action_count(business_id, action, plan_code, now)

    def _limit_key_for(self, action: ActionKey, plan_code: PlanCode) -> str:
        if action == ActionKey.QUERY:
            return "ai_actions_daily" if plan_code == PlanCode.FREE else "ai_actions_monthly"
        return ACTION_LIMIT_FIELD[action.value]

    def _recommendation_limit_key(self, action: ActionKey, limit_key: str) -> str:
        if action == ActionKey.QUERY and limit_key == "ai_actions_daily":
            return "ai_actions_monthly"
        return limit_key

    def _action_limit(
        self,
        business_id: str,
        action: ActionKey,
        plan_code: PlanCode,
        plan: Any,
        now: datetime | None,
    ) -> UsageLimit:
        limit_key = self._limit_key_for(action, plan_code)
        used, cycle_key = self._usage_service.get_action_count(business_id, action, plan_code, now)
        return self._limit(limit_key, used, plan, cycle_key=cycle_key)

    def _limit(self, limit_key: str, used: int, plan: Any, cycle_key: str | None = None) -> UsageLimit:
        value = plan.limits.get(limit_key, 0)
        limit = int(value) if isinstance(value, int) else 0
        remaining = None if limit == -1 else max(limit - used, 0)
        cycle_scope = self._cycle_scope(cycle_key)
        return UsageLimit(
            used=used,
            limit=limit,
            remaining=remaining,
            cycle_key=cycle_key,
            cycle_scope=cycle_scope,
            reset_label=self._reset_label(cycle_scope),
            is_exceeded=False if limit == -1 else used >= limit,
        )

    def _cycle_scope(self, cycle_key: str | None) -> str:
        if not cycle_key:
            return "current"
        return "daily" if len(cycle_key) == 10 else "monthly"

    def _reset_label(self, cycle_scope: str) -> str:
        if cycle_scope == "daily":
            return "Resets daily"
        if cycle_scope == "monthly":
            return "Resets monthly"
        return "Current workspace total"

    def _denial_message(
        self,
        action: ActionKey,
        display_plan: str,
        limit: int,
        limit_key: str,
        recommended: PlanCode | None,
    ) -> str:
        del action, recommended
        label = limit_key.replace("_monthly", " monthly").replace("_daily", " daily").replace("_", " ")
        if limit == 1 and label.endswith("s"):
            label = label[:-1]
        return f"Your {display_plan} plan includes {limit} {label}."

    def _legacy_plan_for_business(self, business_id: str) -> str | None:
        if not self._business_repo:
            return None
        business = self._business_repo.get_by_id(business_id)
        return getattr(business, "plan", None) if business else None

    def _deny_unknown(self, action_key: str) -> EntitlementDecision:
        return EntitlementDecision(
            allowed=False,
            action_key=ActionKey.QUERY,
            reason=f"Action '{action_key}' is not configured for this plan.",
            current_plan=PlanCode.FREE,
            recommended_plan=None,
            used=0,
            limit=0,
        )

    def _strip_id(self, doc: dict[str, Any] | None) -> dict[str, Any]:
        payload = dict(doc or {})
        payload.pop("_id", None)
        return payload
