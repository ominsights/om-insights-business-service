"""Plan catalog service."""

from __future__ import annotations

from time import monotonic
from typing import Any

from models.business_mode.enums import PlanCode
from models.business_mode.models import PlanConfig
from repositories.business_mode.repositories import PlanConfigRepository
from services.business_mode.config import (
    ACTION_KEYS,
    COST_UNIT_WEIGHTS,
    LIMIT_DISPLAY_KEYS,
    LIMIT_LABELS,
    PLAN_CATALOG,
    PLAN_ORDER,
    PLAN_PROMISES,
    RATE_LIMITS,
    USAGE_LABELS,
    USAGE_UPGRADE_LABELS,
)


class PlanService:
    """Loads plan catalog from MongoDB with hardcoded fallback."""

    CACHE_TTL_SECONDS = 30

    def __init__(self, repo: PlanConfigRepository | None = None):
        self._repo = repo
        self._plan_cache: dict[str, tuple[float, PlanConfig]] = {}

    def get_catalog(self) -> list[PlanConfig]:
        docs = self._repo.list_active() if self._repo else []
        plans = (
            [self._from_doc(doc) for doc in docs] if docs else self._fallback_catalog()
        )
        return sorted(plans, key=lambda plan: plan.sort_order)

    def get_plan(self, plan_code: str | PlanCode | None) -> PlanConfig:
        code = self.normalize_plan_code(plan_code)
        cached = self._plan_cache.get(code.value)
        now = monotonic()
        if cached and now - cached[0] < self.CACHE_TTL_SECONDS:
            return cached[1]
        if self._repo:
            doc = self._repo.find_by_code(code.value)
            if doc:
                plan = self._from_doc(doc)
                self._plan_cache[code.value] = (now, plan)
                return plan
        plan = self._fallback_by_code(code)
        self._plan_cache[code.value] = (now, plan)
        return plan

    def get_limit(self, plan_code: str | PlanCode | None, limit_key: str) -> int | bool:
        return self.get_plan(plan_code).limits.get(limit_key, 0)

    def get_cost_weight(
        self, action_or_weight_key: str, plan_code: str | PlanCode | None = None
    ) -> int:
        catalog = (
            self.get_plan(plan_code or PlanCode.FREE).cost_unit_weights
            or COST_UNIT_WEIGHTS
        )
        return int(
            catalog.get(
                action_or_weight_key, COST_UNIT_WEIGHTS.get(action_or_weight_key, 1)
            )
        )

    def recommended_plan_for(
        self, limit_key: str, current_plan: str | PlanCode | None
    ) -> PlanCode | None:
        current = self.normalize_plan_code(current_plan)
        current_rank = PLAN_ORDER[current.value]
        for plan in self.get_catalog():
            if PLAN_ORDER[plan.plan_code.value] <= current_rank:
                continue
            value = plan.limits.get(limit_key, 0)
            if value == -1 or (isinstance(value, int) and value > 0):
                return plan.plan_code
        return None

    def normalize_plan_code(self, plan_code: str | PlanCode | None) -> PlanCode:
        value = (
            plan_code.value
            if isinstance(plan_code, PlanCode)
            else str(plan_code or "").strip().lower()
        )
        aliases = {
            "pro": "professional",
            "professional_plus": "chambers",
            "firm": "chambers",
        }
        value = aliases.get(value, value)
        try:
            return PlanCode(value)
        except ValueError:
            return PlanCode.FREE

    def plan_rank(self, plan_code: str | PlanCode | None) -> int:
        return PLAN_ORDER[self.normalize_plan_code(plan_code).value]

    def _fallback_catalog(self) -> list[PlanConfig]:
        return [self._fallback_by_code(PlanCode(code)) for code in PLAN_CATALOG]

    def _fallback_by_code(self, plan_code: PlanCode) -> PlanConfig:
        payload = PLAN_CATALOG[plan_code.value]
        return PlanConfig(
            plan_code=plan_code,
            display_name=payload["display_name"],
            price_monthly_inr=payload.get("price_monthly_inr"),
            price_annual_inr=payload.get("price_annual_inr"),
            limits=payload["limits"],
            rate_limits=payload.get("rate_limits") or RATE_LIMITS[plan_code.value],
            action_keys=list(ACTION_KEYS),
            cost_unit_weights=dict(COST_UNIT_WEIGHTS),
            usage_labels=dict(USAGE_LABELS),
            usage_upgrade_labels=dict(USAGE_UPGRADE_LABELS),
            limit_labels=dict(LIMIT_LABELS),
            limit_display_keys=list(LIMIT_DISPLAY_KEYS.get(plan_code.value, [])),
            plan_promise=PLAN_PROMISES.get(plan_code.value),
            sort_order=payload["sort_order"],
            self_serve_checkout_enabled=bool(
                payload.get("self_serve_checkout_enabled", False)
            ),
        )

    def _from_doc(self, doc: dict[str, Any]) -> PlanConfig:
        payload = dict(doc)
        payload.pop("_id", None)
        plan_code = str(payload.get("plan_code"))
        if not payload.get("action_keys"):
            payload["action_keys"] = ACTION_KEYS
        if not payload.get("cost_unit_weights"):
            payload["cost_unit_weights"] = COST_UNIT_WEIGHTS
        if not payload.get("usage_labels"):
            payload["usage_labels"] = USAGE_LABELS
        if not payload.get("usage_upgrade_labels"):
            payload["usage_upgrade_labels"] = USAGE_UPGRADE_LABELS
        if not payload.get("limit_labels"):
            payload["limit_labels"] = LIMIT_LABELS
        if not payload.get("limit_display_keys"):
            payload["limit_display_keys"] = LIMIT_DISPLAY_KEYS.get(plan_code, [])
        if not payload.get("plan_promise"):
            payload["plan_promise"] = PLAN_PROMISES.get(plan_code)
        if not payload.get("rate_limits"):
            payload["rate_limits"] = RATE_LIMITS.get(plan_code, RATE_LIMITS["free"])
        if "self_serve_checkout_enabled" not in payload:
            payload["self_serve_checkout_enabled"] = (
                self._default_self_serve_checkout_enabled(payload)
            )
        return PlanConfig.model_validate(payload)

    def _default_self_serve_checkout_enabled(self, payload: dict[str, Any]) -> bool:
        plan_code = self.normalize_plan_code(payload.get("plan_code"))
        try:
            annual_price = int(payload.get("price_annual_inr") or 0)
        except (TypeError, ValueError):
            annual_price = 0
        return (
            plan_code not in {PlanCode.FREE, PlanCode.ENTERPRISE} and annual_price > 0
        )
