"""Vertical capacity hooks for Business Mode enforcement.

Business Mode owns the generic plan-limit decision. Each vertical owns the
record mutations for its own resources. This dispatcher keeps `container.py`
from importing Legal internals directly while leaving the one-vertical registry
explicit until a second production vertical arrives.
"""

from __future__ import annotations

from typing import Any

from services.business_mode.ports import CapacityResourceHandlerPort


def build_vertical_capacity_handlers(
    core_container: Any,
) -> list[CapacityResourceHandlerPort]:
    """Build capacity handlers contributed by currently enabled verticals."""

    # Legal is the only production vertical with plan-gated durable resources
    # today. Replace this explicit list with registration/discovery before the
    # second vertical contributes capacity handlers.
    from services.verticals.legal.adapters import build_legal_capacity_handlers

    return build_legal_capacity_handlers(core_container)
