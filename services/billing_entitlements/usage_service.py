"""Usage ledger and cycle rollup service."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from models.billing_entitlements.enums import ActionKey, PlanCode
from models.billing_entitlements.models import UsageEvent, UsageSummary
from repositories.billing_entitlements import UsageEventRepository, UsageSummaryRepository
from services.billing_entitlements.plan_service import PlanService
from services.billing_entitlements.ports import QueryUsageRecorderPort

ACTION_WEIGHT_KEY = {
    ActionKey.QUERY.value: "query",
    ActionKey.GENERATE_HEARING_PACKET.value: "hearing_packet",
    ActionKey.EXTRACT_LEGAL_OBLIGATIONS.value: "query_with_documents",
    ActionKey.EXPORT_MATTER_PACKET.value: "export",
    ActionKey.UPLOAD_DOCUMENT.value: "ocr_upload",
}


def _usage_idempotency_key(
    *,
    business_id: str,
    user_id: str | None,
    action_key: str,
    idempotency_key: str,
) -> str:
    raw = "|".join([business_id, user_id or "", action_key, idempotency_key.strip()])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class UsageService(QueryUsageRecorderPort):
    """Records immutable usage events and returns current-cycle summaries."""

    def __init__(
        self,
        event_repo: UsageEventRepository,
        summary_repo: UsageSummaryRepository,
        plan_service: PlanService,
    ):
        self._event_repo = event_repo
        self._summary_repo = summary_repo
        self._plan_service = plan_service

    def cycle_key_for(
        self,
        action_key: str | ActionKey,
        plan_code: str | PlanCode | None = None,
        now: datetime | None = None,
    ) -> str:
        current = now or datetime.now(timezone.utc)
        action = action_key.value if isinstance(action_key, ActionKey) else str(action_key)
        plan = self._plan_service.normalize_plan_code(plan_code)
        if action in {ActionKey.QUERY.value, ActionKey.EXTRACT_LEGAL_OBLIGATIONS.value} and plan == PlanCode.FREE:
            return current.strftime("%Y-%m-%d")
        return current.strftime("%Y-%m")

    def record_usage(
        self,
        *,
        business_id: str,
        user_id: str | None,
        action_key: str | ActionKey,
        plan_code: str | PlanCode | None = None,
        cost_units: int | None = None,
        metadata: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> UsageEvent:
        action = action_key if isinstance(action_key, ActionKey) else ActionKey(str(action_key))
        cycle_key = self.cycle_key_for(action, plan_code, now)
        weight_key = ACTION_WEIGHT_KEY.get(action.value, action.value)
        units = int(cost_units if cost_units is not None else self._plan_service.get_cost_weight(weight_key, plan_code))
        event = UsageEvent(
            business_id=business_id,
            user_id=user_id,
            action_key=action,
            cost_units=max(units, 0),
            cycle_key=cycle_key,
            occurred_at=now or datetime.now(timezone.utc),
            metadata=metadata or {},
        )
        event_payload = event.model_dump(mode="python")
        event_payload["action_key"] = action.value
        raw_idempotency_key = str((metadata or {}).get("idempotency_key") or "").strip()
        if raw_idempotency_key:
            event_payload["usage_idempotency_key"] = _usage_idempotency_key(
                business_id=business_id,
                user_id=user_id,
                action_key=action.value,
                idempotency_key=raw_idempotency_key,
            )
        if self._event_repo.insert_once(event_payload):
            self._summary_repo.increment_for_event(event_payload)
        return event

    def get_cycle_summary(
        self,
        business_id: str,
        *,
        action_key: str | ActionKey | None = None,
        plan_code: str | PlanCode | None = None,
        now: datetime | None = None,
    ) -> UsageSummary:
        cycle_key = self.cycle_key_for(action_key or ActionKey.QUERY, plan_code, now)
        doc = self._summary_repo.get_summary(business_id, cycle_key)
        if not doc:
            return UsageSummary(business_id=business_id, cycle_key=cycle_key)
        payload = dict(doc)
        payload.pop("_id", None)
        return UsageSummary.model_validate(payload)

    def get_action_count(
        self,
        business_id: str,
        action_key: str | ActionKey,
        plan_code: str | PlanCode | None,
        now: datetime | None = None,
    ) -> tuple[int, str]:
        summary = self.get_cycle_summary(
            business_id,
            action_key=action_key,
            plan_code=plan_code,
            now=now,
        )
        action = action_key.value if isinstance(action_key, ActionKey) else str(action_key)
        return int(summary.counters.get(action, 0)), summary.cycle_key
