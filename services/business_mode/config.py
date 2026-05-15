"""Config-driven defaults for Business Mode.

MongoDB `plan_configs` is authoritative when populated. These constants are
the deploy-safe fallback and seed source.
"""

from __future__ import annotations

from typing import Any

from models.business_mode.enums import ActionKey, PlanCode

ACTION_KEYS = [action.value for action in ActionKey]

COST_UNIT_WEIGHTS: dict[str, int] = {
    "query": 1,
    "query_with_documents": 2,
    "long_document_analysis": 3,
    "hearing_packet": 5,
    "export": 1,
    "ocr_upload": 2,
}

USAGE_LABELS: dict[str, str] = {
    "active_matters": "Active matters",
    "ai_actions": "AI actions",
    "hearing_packets": "Hearing packets",
    "ai_exports": "AI exports",
    "storage_bytes": "Storage",
    "linked_documents": "Documents",
    "kb_entries": "Knowledge entries",
    "custom_tools": "Custom tools",
}

USAGE_UPGRADE_LABELS: dict[str, str] = {
    "active_matters": "View plans for more active matters",
    "ai_actions": "View plans for more AI actions",
    "hearing_packets": "View plans for more hearing packets",
    "storage_bytes": "View plans for more document storage",
    "custom_tools": "View plans to add custom tools",
}

LIMIT_LABELS: dict[str, str] = {
    "active_matters": "Matters",
    "ai_actions_daily": "AI actions",
    "ai_actions_monthly": "AI actions",
    "hearing_packets_monthly": "Packets",
    "storage_bytes": "Storage",
    "kb_entries": "KB entries",
    "custom_tools": "Custom tools",
}

LIMIT_DISPLAY_KEYS: dict[str, list[str]] = {
    "free": [
        "active_matters",
        "ai_actions_daily",
        "hearing_packets_monthly",
        "storage_bytes",
        "kb_entries",
        "custom_tools",
    ],
    "starter": [
        "active_matters",
        "ai_actions_monthly",
        "hearing_packets_monthly",
        "storage_bytes",
        "kb_entries",
        "custom_tools",
    ],
    "professional": [
        "active_matters",
        "ai_actions_monthly",
        "hearing_packets_monthly",
        "storage_bytes",
        "kb_entries",
        "custom_tools",
    ],
    "chambers": [
        "active_matters",
        "ai_actions_monthly",
        "hearing_packets_monthly",
        "storage_bytes",
        "kb_entries",
        "custom_tools",
    ],
    "enterprise": [
        "active_matters",
        "ai_actions_monthly",
        "hearing_packets_monthly",
        "storage_bytes",
        "kb_entries",
        "custom_tools",
    ],
}

PLAN_PROMISES: dict[str, str] = {
    "free": "Try one real matter-readiness loop",
    "starter": "Prepare up to 3 active matters",
    "professional": "Run your full solo practice with 25 active matters",
    "chambers": "Share matter readiness across a small team",
    "enterprise": "Custom access, seats, support, and controls",
}

RATE_LIMITS: dict[str, dict[str, int]] = {
    "free": {"query_per_minute": 10, "general_per_minute": 30},
    "starter": {"query_per_minute": 20, "general_per_minute": 60},
    "professional": {"query_per_minute": 30, "general_per_minute": 100},
    "chambers": {"query_per_minute": 60, "general_per_minute": 200},
    "enterprise": {"query_per_minute": 120, "general_per_minute": 500},
}

PLAN_ORDER = {
    PlanCode.FREE.value: 0,
    PlanCode.STARTER.value: 1,
    PlanCode.PROFESSIONAL.value: 2,
    PlanCode.CHAMBERS.value: 3,
    PlanCode.ENTERPRISE.value: 4,
}

PLAN_TO_MCP_TIER = {
    PlanCode.FREE.value: "free",
    PlanCode.STARTER.value: "free",
    PlanCode.PROFESSIONAL.value: "pro",
    PlanCode.CHAMBERS.value: "pro",
    PlanCode.ENTERPRISE.value: "enterprise",
}


def mcp_tier_for_plan(plan_code: str | PlanCode | None) -> str:
    """Map Business Mode plan codes to MCP tool catalog tier labels."""
    normalized = (
        plan_code.value
        if isinstance(plan_code, PlanCode)
        else str(plan_code or "").strip().lower()
    )
    return PLAN_TO_MCP_TIER.get(normalized, "free")


ACTION_LIMIT_FIELD = {
    ActionKey.QUERY.value: "ai_actions",
    ActionKey.CREATE_LEGAL_MATTER.value: "active_matters",
    ActionKey.GENERATE_HEARING_PACKET.value: "hearing_packets_monthly",
    ActionKey.EXTRACT_LEGAL_OBLIGATIONS.value: "ai_actions",
    ActionKey.EXPORT_MATTER_PACKET.value: "ai_export_monthly",
    ActionKey.UPLOAD_DOCUMENT.value: "linked_documents",
    ActionKey.PUBLISH_CUSTOM_TOOL.value: "custom_tools",
    ActionKey.CREATE_KB_ENTRY.value: "kb_entries",
    ActionKey.LINK_MATTER_DOCUMENT.value: "linked_documents",
}

MONTHLY_ACTIONS = {
    ActionKey.GENERATE_HEARING_PACKET.value,
    ActionKey.EXPORT_MATTER_PACKET.value,
}


def _limits(
    *,
    active_matters: int,
    ai_actions_daily: int,
    ai_actions_monthly: int,
    hearing_packets_monthly: int,
    linked_documents: int,
    storage_bytes: int,
    kb_entries: int,
    custom_tools: int,
    team_seats: int,
    ai_export_monthly: int,
    cross_matter_memory: bool,
    priority_queue: bool,
) -> dict[str, int | bool]:
    return {
        "active_matters": active_matters,
        "ai_actions_daily": ai_actions_daily,
        "ai_actions_monthly": ai_actions_monthly,
        "hearing_packets_monthly": hearing_packets_monthly,
        "linked_documents": linked_documents,
        "storage_bytes": storage_bytes,
        "kb_entries": kb_entries,
        "custom_tools": custom_tools,
        "team_seats": team_seats,
        "own_document_export": True,
        "ai_export_monthly": ai_export_monthly,
        "cross_matter_memory": cross_matter_memory,
        "priority_queue": priority_queue,
    }


PLAN_CATALOG: dict[str, dict[str, Any]] = {
    "free": {
        "display_name": "Free",
        "price_monthly_inr": 0,
        "price_annual_inr": 0,
        "sort_order": 0,
        "self_serve_checkout_enabled": False,
        "limits": _limits(
            active_matters=1,
            ai_actions_daily=8,
            ai_actions_monthly=0,
            hearing_packets_monthly=1,
            linked_documents=10,
            storage_bytes=500 * 1024 * 1024,
            kb_entries=3,
            custom_tools=0,
            team_seats=1,
            ai_export_monthly=0,
            cross_matter_memory=False,
            priority_queue=False,
        ),
        "rate_limits": RATE_LIMITS["free"],
    },
    "starter": {
        "display_name": "Starter",
        "price_monthly_inr": 399,
        "price_annual_inr": 3999,
        "sort_order": 1,
        "self_serve_checkout_enabled": True,
        "limits": _limits(
            active_matters=3,
            ai_actions_daily=0,
            ai_actions_monthly=150,
            hearing_packets_monthly=3,
            linked_documents=50,
            storage_bytes=2 * 1024 * 1024 * 1024,
            kb_entries=10,
            custom_tools=0,
            team_seats=1,
            ai_export_monthly=5,
            cross_matter_memory=False,
            priority_queue=False,
        ),
        "rate_limits": RATE_LIMITS["starter"],
    },
    "professional": {
        "display_name": "Professional",
        "price_monthly_inr": 899,
        "price_annual_inr": 8999,
        "sort_order": 2,
        "self_serve_checkout_enabled": True,
        "limits": _limits(
            active_matters=25,
            ai_actions_daily=0,
            ai_actions_monthly=750,
            hearing_packets_monthly=20,
            linked_documents=250,
            storage_bytes=10 * 1024 * 1024 * 1024,
            kb_entries=50,
            custom_tools=3,
            team_seats=1,
            ai_export_monthly=50,
            cross_matter_memory=True,
            priority_queue=False,
        ),
        "rate_limits": RATE_LIMITS["professional"],
    },
    "chambers": {
        "display_name": "Chambers",
        "price_monthly_inr": 2499,
        "price_annual_inr": 24999,
        "sort_order": 3,
        "self_serve_checkout_enabled": True,
        "limits": _limits(
            active_matters=100,
            ai_actions_daily=0,
            ai_actions_monthly=2500,
            hearing_packets_monthly=75,
            linked_documents=1000,
            storage_bytes=30 * 1024 * 1024 * 1024,
            kb_entries=200,
            custom_tools=10,
            team_seats=3,
            ai_export_monthly=200,
            cross_matter_memory=True,
            priority_queue=True,
        ),
        "rate_limits": RATE_LIMITS["chambers"],
    },
    "enterprise": {
        "display_name": "Enterprise",
        "price_monthly_inr": None,
        "price_annual_inr": None,
        "sort_order": 4,
        "self_serve_checkout_enabled": False,
        "limits": _limits(
            active_matters=-1,
            ai_actions_daily=-1,
            ai_actions_monthly=-1,
            hearing_packets_monthly=-1,
            linked_documents=-1,
            storage_bytes=-1,
            kb_entries=-1,
            custom_tools=-1,
            team_seats=-1,
            ai_export_monthly=-1,
            cross_matter_memory=True,
            priority_queue=True,
        ),
        "rate_limits": RATE_LIMITS["enterprise"],
    },
}
