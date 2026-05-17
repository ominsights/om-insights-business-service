"""Reviewability rules for legal provider change signals."""

from __future__ import annotations

from typing import Any

from models.verticals.legal import normalize_court_status
from services.verticals.legal.policies.change_signal_evaluator import (
    sort_change_signals,
)

BASELINE_PROVIDER_OBSERVATION_SIGNAL_KINDS = {
    "next_date_seen",
    "orders_seen",
    "provider_warnings",
}


def is_non_material_change_signal(signal: dict[str, Any]) -> bool:
    """Return True for stored provider observations that should not enter review queues."""

    if signal.get("change_kind") in BASELINE_PROVIDER_OBSERVATION_SIGNAL_KINDS:
        return True
    if signal.get("change_kind") != "status_changed":
        return False

    previous_status = normalize_court_status(signal.get("previous_value"))
    new_status = normalize_court_status(signal.get("new_value"))
    return bool(previous_status and new_status and previous_status == new_status)


def is_resolved_change_signal_for_matter(
    signal: dict[str, Any],
    *,
    matter_status: str | None,
) -> bool:
    """Return True when a historical signal no longer needs lawyer attention."""

    if is_non_material_change_signal(signal):
        return True
    if signal.get("change_kind") != "status_changed":
        return False

    current_status = normalize_court_status(matter_status)
    new_status = normalize_court_status(signal.get("new_value"))
    # Active is the continuing work state. Once the matter already reflects
    # active, do not keep a stale yellow review banner for old active deltas.
    return bool(current_status == "active" and new_status == "active")


def reviewable_change_signals_for_matter(
    matter: dict[str, Any],
    signals: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Filter to court updates that still need lawyer review for this matter."""

    matter_status = matter.get("status")
    reviewable = [
        signal for signal in signals if not is_resolved_change_signal_for_matter(signal, matter_status=matter_status)
    ]
    return sort_change_signals(reviewable, matter=matter)
