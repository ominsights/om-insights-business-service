"""Source signal hint defaults for downstream Legal AI workflows."""

from __future__ import annotations

from typing import Any


def empty_source_signal_hints() -> dict[str, list[dict[str, Any]]]:
    """Return the stable empty signal shape shared by summary, obligations, and readiness."""

    return {
        "possible_obligations": [],
        "readiness_flags": [],
        "new_issue_candidates": [],
    }
