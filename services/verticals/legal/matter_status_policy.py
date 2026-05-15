"""Legal matter status policy used by route guards and matter services."""

from __future__ import annotations

from typing import Any

from models.verticals.legal import MatterStatus

ACTIVE_MATTER_LIMIT_STATUSES = {"active", "stayed"}


def counts_against_active_matter_limit(status_value: MatterStatus | str | None) -> bool:
    """Return whether a status consumes the plan's active-matter capacity."""
    value = (
        status_value.value if isinstance(status_value, MatterStatus) else status_value
    )
    return str(value or "").strip().lower() in ACTIVE_MATTER_LIMIT_STATUSES


def is_system_managed_matter_status(status_value: MatterStatus | str | None) -> bool:
    """Return whether the status can only be assigned by plan enforcement."""
    value = (
        status_value.value if isinstance(status_value, MatterStatus) else status_value
    )
    return str(value or "").strip().lower() == MatterStatus.inactive_over_limit.value


def activates_matter_capacity(
    current_status: MatterStatus | str | None,
    requested_status: MatterStatus | str | None,
) -> bool:
    """Return whether a status transition starts consuming active-matter capacity."""
    current_value = (
        current_status.value
        if isinstance(current_status, MatterStatus)
        else current_status
    )
    return (
        requested_status is not None
        and str(current_value or "").strip().lower()
        != MatterStatus.inactive_over_limit.value
        and not counts_against_active_matter_limit(current_status)
        and counts_against_active_matter_limit(requested_status)
    )


def normalize_status_value(status_value: Any) -> str:
    """Normalize free-form stored status values for policy comparisons."""
    value = (
        status_value.value if isinstance(status_value, MatterStatus) else status_value
    )
    return str(value or "").strip().lower()
