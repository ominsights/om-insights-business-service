"""Business Mode entitlement snapshots methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.business_mode.entitlements.dependencies import *


class EntitlementSnapshotsMixin:
    """Internal service slice mixed into the public facade."""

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
