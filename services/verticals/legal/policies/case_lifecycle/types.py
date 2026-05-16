"""Small internal value objects for case lifecycle policy decisions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LifecycleEvidence:
    """Source-backed fact that can refine a Legal matter lifecycle signal."""

    kind: str
    text: str
    source_ref: str
    event_date: str | None
    priority: int
    confidence: str
