"""Business Mode entitlement decisions methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.business_mode.entitlements.dependencies import *


class EntitlementDecisionsMixin:
    """Internal service slice mixed into the public facade."""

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
            action = (
                action_key
                if isinstance(action_key, ActionKey)
                else ActionKey(str(action_key))
            )
        except ValueError:
            return self._deny_unknown(str(action_key))

        plan_code, _, _, _ = self.resolve_effective_plan(
            business_id, user_id=user_id, now=now
        )
        plan = self._plan_service.get_plan(plan_code)
        limit_key = self._limit_key_for(action, plan_code)
        used, cycle_key = self._used_for_action(
            business_id, action, plan_code, metadata or {}, now
        )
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
            storage_limit = self._plan_service.get_plan(plan_code).limits.get(
                "storage_bytes", 0
            )
            projected_storage = doc_usage["bytes"] + upload_size
            if (
                isinstance(storage_limit, int)
                and storage_limit != -1
                and projected_storage > storage_limit
            ):
                return projected_storage, "storage_bytes"
            return doc_usage["count"], None
        return self._usage_service.get_action_count(business_id, action, plan_code, now)

    def _limit_key_for(self, action: ActionKey, plan_code: PlanCode) -> str:
        if action in {ActionKey.QUERY, ActionKey.EXTRACT_LEGAL_OBLIGATIONS}:
            return (
                "ai_actions_daily"
                if plan_code == PlanCode.FREE
                else "ai_actions_monthly"
            )
        return ACTION_LIMIT_FIELD[action.value]

    def _recommendation_limit_key(self, action: ActionKey, limit_key: str) -> str:
        if (
            action in {ActionKey.QUERY, ActionKey.EXTRACT_LEGAL_OBLIGATIONS}
            and limit_key == "ai_actions_daily"
        ):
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
        used, cycle_key = self._usage_service.get_action_count(
            business_id, action, plan_code, now
        )
        return self._limit(limit_key, used, plan, cycle_key=cycle_key)

    def _limit(
        self, limit_key: str, used: int, plan: Any, cycle_key: str | None = None
    ) -> UsageLimit:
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

    def _denial_message(
        self,
        action: ActionKey,
        display_plan: str,
        limit: int,
        limit_key: str,
        recommended: PlanCode | None,
    ) -> str:
        del action, recommended
        label = (
            limit_key.replace("_monthly", " monthly")
            .replace("_daily", " daily")
            .replace("_", " ")
        )
        if limit == 1 and label.endswith("s"):
            label = label[:-1]
        return f"Your {display_plan} plan includes {limit} {label}."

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
