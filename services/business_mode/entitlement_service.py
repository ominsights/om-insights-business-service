"""Business Mode entitlement decisions."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from time import monotonic
from typing import Any

from shared_layer.logging import StructuredLogger

from models.business_mode.enums import ActionKey, PlanCode, SubscriptionStatus
from models.business_mode.models import (
    AccessGrant,
    EntitlementDecision,
    EntitlementSnapshot,
    SubscriptionRecord,
    UsageLimit,
)
from repositories.business_mode.repositories import (
    AccessGrantRepository,
    SubscriptionRepository,
    UsageRepository,
)
from services.business_mode.config import ACTION_LIMIT_FIELD, PLAN_ORDER
from services.business_mode.plan_service import PlanService
from services.business_mode.usage_service import UsageService

_SNAPSHOT_EXECUTOR = ThreadPoolExecutor(
    max_workers=8, thread_name_prefix="business-mode-snapshot"
)
_SLOW_SNAPSHOT_THRESHOLD_MS = 1200

logger = StructuredLogger.get_logger("business-service.business-mode")


def _timed_snapshot_read(
    label: str, fn: Any, *args: Any, **kwargs: Any
) -> tuple[str, Any, float]:
    started = monotonic()
    result = fn(*args, **kwargs)
    return label, result, round((monotonic() - started) * 1000, 2)


class EntitlementService:
    """Resolves effective plan and answers can/cannot decisions."""

    LEGACY_PLAN_CACHE_TTL_SECONDS = 30

    def __init__(
        self,
        *,
        plan_service: PlanService,
        usage_service: UsageService,
        usage_repo: UsageRepository,
        subscription_repo: SubscriptionRepository,
        grant_repo: AccessGrantRepository,
        business_repo: Any | None = None,
        context_engine_adapter: Any | None = None,
        mcp_server_adapter: Any | None = None,
    ):
        self._plan_service = plan_service
        self._usage_service = usage_service
        self._usage_repo = usage_repo
        self._subscription_repo = subscription_repo
        self._grant_repo = grant_repo
        self._business_repo = business_repo
        self._context_engine_adapter = context_engine_adapter
        self._mcp_server_adapter = mcp_server_adapter
        self._legacy_plan_cache: dict[str, tuple[float, str | None]] = {}

    def resolve_effective_plan(
        self,
        business_id: str,
        *,
        user_id: str | None = None,
        legacy_plan: str | None = None,
        now: datetime | None = None,
    ) -> tuple[
        PlanCode, SubscriptionStatus, SubscriptionRecord | None, AccessGrant | None
    ]:
        current = now or datetime.now(timezone.utc)
        grant_future = _SNAPSHOT_EXECUTOR.submit(
            self._grant_repo.find_active,
            business_id,
            user_id=user_id,
            now=current,
        )
        subscription_future = _SNAPSHOT_EXECUTOR.submit(
            self._subscription_repo.find_by_business, business_id
        )
        legacy_future = (
            None
            if legacy_plan is not None
            else _SNAPSHOT_EXECUTOR.submit(self._legacy_plan_for_business, business_id)
        )

        grants = [
            AccessGrant.model_validate(self._strip_id(doc))
            for doc in grant_future.result()
        ]
        best_grant = self._best_grant(grants)

        sub_doc = subscription_future.result()
        subscription = (
            SubscriptionRecord.model_validate(self._strip_id(sub_doc))
            if sub_doc
            else None
        )

        candidates: list[tuple[PlanCode, SubscriptionStatus, int, str]] = [
            (PlanCode.FREE, SubscriptionStatus.FREE, 0, "free")
        ]
        if subscription and subscription.is_usable(current):
            candidates.append(
                (subscription.plan_code, subscription.status, 2, "subscription")
            )
        if best_grant:
            candidates.append(
                (best_grant.plan_code, SubscriptionStatus.ACTIVE, 1, "grant")
            )

        fallback = (
            legacy_plan
            if legacy_plan is not None
            else legacy_future.result() if legacy_future else None
        )
        fallback_code = self._plan_service.normalize_plan_code(fallback)
        if subscription is None and fallback_code in {
            PlanCode.PROFESSIONAL,
            PlanCode.CHAMBERS,
            PlanCode.ENTERPRISE,
        }:
            candidates.append((fallback_code, SubscriptionStatus.ACTIVE, 0, "legacy"))

        plan_code, status, _, source = max(
            candidates,
            key=lambda item: (PLAN_ORDER[item[0].value], item[2]),
        )
        if subscription and not subscription.is_usable(current):
            self._enforce_effective_capacity_after_access_drop(
                business_id=business_id,
                effective_plan_code=plan_code,
                previous_plan_code=subscription.plan_code,
            )
        selected_grant = (
            best_grant
            if best_grant and source == "grant"
            else (best_grant if best_grant else None)
        )
        return plan_code, status, subscription, selected_grant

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

    def get_snapshot(
        self,
        business_id: str,
        *,
        user_id: str | None = None,
        user_role: str = "owner",
        now: datetime | None = None,
    ) -> EntitlementSnapshot:
        snapshot_started = monotonic()
        current = now or datetime.now(timezone.utc)
        plan_started = monotonic()
        plan_code, status, subscription, grant = self.resolve_effective_plan(
            business_id,
            user_id=user_id,
            now=current,
        )
        plan_resolve_ms = round((monotonic() - plan_started) * 1000, 2)
        plan = self._plan_service.get_plan(plan_code)
        futures = {
            "matter_usage": _SNAPSHOT_EXECUTOR.submit(
                _timed_snapshot_read,
                "matter_usage",
                self._usage_repo.matter_usage,
                business_id,
            ),
            "document_usage": _SNAPSHOT_EXECUTOR.submit(
                _timed_snapshot_read,
                "document_usage",
                self._usage_repo.document_usage,
                business_id,
            ),
            "kb_entries": _SNAPSHOT_EXECUTOR.submit(
                _timed_snapshot_read,
                "kb_entries",
                self._usage_repo.count_kb_entries,
                business_id,
            ),
            "custom_tools": _SNAPSHOT_EXECUTOR.submit(
                _timed_snapshot_read,
                "custom_tools",
                self._usage_repo.count_custom_tools,
                business_id,
            ),
            "ai_actions": _SNAPSHOT_EXECUTOR.submit(
                _timed_snapshot_read,
                "ai_actions",
                self._action_limit,
                business_id,
                ActionKey.QUERY,
                plan_code,
                plan,
                current,
            ),
            "hearing_packets": _SNAPSHOT_EXECUTOR.submit(
                _timed_snapshot_read,
                "hearing_packets",
                self._action_limit,
                business_id,
                ActionKey.GENERATE_HEARING_PACKET,
                plan_code,
                plan,
                current,
            ),
            "ai_exports": _SNAPSHOT_EXECUTOR.submit(
                _timed_snapshot_read,
                "ai_exports",
                self._action_limit,
                business_id,
                ActionKey.EXPORT_MATTER_PACKET,
                plan_code,
                plan,
                current,
            ),
        }
        read_timings_ms: dict[str, float] = {}

        def _read_result(name: str) -> Any:
            label, value, duration_ms = futures[name].result()
            read_timings_ms[label] = duration_ms
            return value

        matter_usage = _read_result("matter_usage")
        document_usage = _read_result("document_usage")
        usage = {
            "active_matters": self._limit(
                "active_matters", matter_usage["active_matters"], plan
            ),
            "ai_actions": _read_result("ai_actions"),
            "hearing_packets": _read_result("hearing_packets"),
            "ai_exports": _read_result("ai_exports"),
            "storage_bytes": self._limit(
                "storage_bytes",
                document_usage["bytes"],
                plan,
            ),
            "linked_documents": self._limit(
                "linked_documents",
                document_usage["count"],
                plan,
            ),
            "kb_entries": self._limit("kb_entries", _read_result("kb_entries"), plan),
            "custom_tools": self._limit(
                "custom_tools", _read_result("custom_tools"), plan
            ),
        }
        total_duration_ms = round((monotonic() - snapshot_started) * 1000, 2)
        log_method = (
            logger.warning
            if total_duration_ms >= _SLOW_SNAPSHOT_THRESHOLD_MS
            else logger.info
        )
        log_method(
            "Business Mode entitlement snapshot assembled",
            business_id=business_id,
            user_id=user_id,
            plan=plan_code.value,
            status=status.value,
            duration_ms=total_duration_ms,
            plan_resolve_ms=plan_resolve_ms,
            read_timings_ms=read_timings_ms,
            slow_threshold_ms=_SLOW_SNAPSHOT_THRESHOLD_MS,
        )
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

    def _enforce_effective_capacity_after_access_drop(
        self,
        *,
        business_id: str,
        effective_plan_code: PlanCode,
        previous_plan_code: PlanCode,
    ) -> None:
        if self._plan_service.plan_rank(
            effective_plan_code
        ) >= self._plan_service.plan_rank(previous_plan_code):
            return
        plan = self._plan_service.get_plan(effective_plan_code)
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
                business_id, kb_limit
            )
        )
        custom_tools_disabled = (
            0
            if custom_tool_limit == -1
            else self._usage_repo.deactivate_over_limit_custom_tools(
                business_id, custom_tool_limit
            )
        )
        if matters_marked or kb_deactivated or custom_tools_disabled:
            self._invalidate_capacity_caches(
                business_id,
                kb_changed=kb_deactivated > 0,
                tools_changed=custom_tools_disabled > 0,
                source="EntitlementService.access_drop",
            )
            logger.warning(
                "Business Mode capacity enforced after access drop",
                business_id=business_id,
                previous_plan=previous_plan_code.value,
                effective_plan=effective_plan_code.value,
                matters_marked_inactive=matters_marked,
                kb_entries_deactivated=kb_deactivated,
                custom_tools_disabled=custom_tools_disabled,
            )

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

    def _best_grant(self, grants: list[AccessGrant]) -> AccessGrant | None:
        if not grants:
            return None
        return max(
            grants,
            key=lambda item: (PLAN_ORDER[item.plan_code.value], item.expires_at),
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

    def _legacy_plan_for_business(self, business_id: str) -> str | None:
        if not self._business_repo:
            return None
        cached = self._legacy_plan_cache.get(business_id)
        current = monotonic()
        if cached and current - cached[0] < self.LEGACY_PLAN_CACHE_TTL_SECONDS:
            return cached[1]
        business = self._business_repo.get_by_id(business_id)
        plan = getattr(business, "plan", None) if business else None
        self._legacy_plan_cache[business_id] = (current, plan)
        return plan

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
