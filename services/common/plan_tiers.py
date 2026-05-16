"""Plan-to-runtime-tier mapping.

Business Mode plan codes are product plans. CE/MCP runtime tiers are integration
capability labels. Keeping this mapping in one neutral module prevents query,
legal, and tool-catalog paths from drifting as plans evolve.
"""

from __future__ import annotations

from models.business_mode.enums import PlanCode

PLAN_TO_RUNTIME_TIER: dict[str, str] = {
    PlanCode.FREE.value: "free",
    PlanCode.STARTER.value: "free",
    PlanCode.PROFESSIONAL.value: "pro",
    PlanCode.CHAMBERS.value: "pro",
    PlanCode.ENTERPRISE.value: "enterprise",
    # Legacy and UI aliases still appear in older tokens/data.
    "pro": "pro",
    "professional": "pro",
}


def runtime_tier_for_plan(plan_code: str | PlanCode | None) -> str:
    """Map a Business Mode plan or legacy plan alias to a runtime tier label."""
    normalized = (
        plan_code.value
        if isinstance(plan_code, PlanCode)
        else str(plan_code or "").strip().lower()
    )
    return PLAN_TO_RUNTIME_TIER.get(normalized, "free")


def ce_tier_for_plan(plan_code: str | PlanCode | None) -> str:
    """Runtime tier label sent to Context Engine."""
    return runtime_tier_for_plan(plan_code)


def mcp_tier_for_plan(plan_code: str | PlanCode | None) -> str:
    """Runtime tier label used by MCP tool catalog filtering."""
    return runtime_tier_for_plan(plan_code)

