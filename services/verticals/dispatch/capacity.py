"""Vertical capacity hooks for Billing Entitlements enforcement.

Billing Entitlements owns the generic plan-limit decision. Each vertical owns the
record mutations for its own resources. This dispatcher keeps `container.py`
from importing Legal internals directly while leaving the one-vertical registry
explicit until a second production vertical arrives.
"""

from __future__ import annotations

from typing import Any

from services.billing_entitlements.ports import CapacityResourceHandlerPort
from services.verticals.dispatch.registry import capacity_handlers


def build_vertical_capacity_handlers(
    core_container: Any,
) -> list[CapacityResourceHandlerPort]:
    """Build capacity handlers contributed by currently enabled verticals."""

    return capacity_handlers(core_container)
