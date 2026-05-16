"""Text, source-reference, and date helpers for lifecycle policy code."""

from __future__ import annotations

from datetime import date
from typing import Any


def normalized_text(value: Any) -> str:
    """Normalize provider/lawyer text for conservative phrase matching."""
    return " ".join(
        str(value or "").replace("_", " ").replace("-", " ").strip().lower().split()
    )


def safe_date_string(value: Any) -> str | None:
    """Return an ISO date string when provider data contains a parseable date."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return None


def date_sort_value(value: str | None) -> str:
    """Return a sortable date string with an old sentinel for missing values."""
    return safe_date_string(value) or "0000-00-00"


def date_rank(value: str | None) -> int:
    """Return an ordinal rank so newer evidence can win deterministic sorting."""
    safe_value = safe_date_string(value)
    if not safe_value:
        return 0
    return date.fromisoformat(safe_value).toordinal()


def is_after(left: str, right: str | None) -> bool:
    """Return whether one provider date is strictly after another."""
    if not right:
        return True
    return date_sort_value(left) > date_sort_value(right)


def dedupe_refs(source_refs: list[str]) -> list[str]:
    """Preserve first-seen source references while removing blanks/duplicates."""
    return [
        item
        for item in dict.fromkeys(
            ref.strip() for ref in source_refs if ref and ref.strip()
        )
    ]
