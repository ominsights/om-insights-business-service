"""Substantial-update policy for Legal matter intelligence briefs.

Source deltas answer "what changed?" This module answers the narrower product
question: is it worth asking the lawyer to spend a full brief update now?

The policy is intentionally conservative for launch. Court/provider facts keep
their own factual surfaces, while brief updates are reserved for substantial
lawyer-owned material or representation changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SUBSTANTIAL_BRIEF_UPDATE_SCORE_THRESHOLD = 7
HIGH_IMPACT_DOCUMENT_ROLES = {"order", "pleading", "evidence"}
SCORE_BY_SOURCE_TYPE = {
    "uploaded_document": 2,
    "lawyer_note": 1,
    "hearing_outcome": 2,
}
SCOREABLE_DOCUMENT_CHANGE_CLASSES = {
    "source_added",
    "content_changed",
    "context_changed",
    "processing_enriched",
}
SCOREABLE_TEXT_CHANGE_CLASSES = {
    "source_added",
    "content_changed",
    "context_changed",
}


@dataclass(frozen=True)
class BriefUpdateDecision:
    """Public refresh decision derived from a source delta."""

    can_refresh: bool
    status: str
    source_count: int = 0
    score: int = 0
    reason_codes: list[str] = field(default_factory=list)


def decide_brief_update(source_delta: dict[str, Any]) -> BriefUpdateDecision:
    """Return whether the current source delta merits one full brief update."""

    if not isinstance(source_delta, dict):
        return BriefUpdateDecision(can_refresh=False, status="clean")

    reasons: list[str] = []
    source_count = 0
    score = 0

    representation_changes = _items(source_delta, "representation_context")
    if representation_changes:
        source_count += len(representation_changes)
        reasons.append("representation_context_changed")

    removed_sources = _items(source_delta, "removed_sources")
    if removed_sources:
        source_count += len(removed_sources)
        reasons.append("checked_material_removed")

    documents = _items(source_delta, "documents")
    for document in documents:
        if not _scoreable_document(document):
            continue
        source_count += 1
        role = _source_role(document)
        if role in HIGH_IMPACT_DOCUMENT_ROLES:
            score += SUBSTANTIAL_BRIEF_UPDATE_SCORE_THRESHOLD
            reasons.append(f"{role}_document_changed")
        else:
            score += SCORE_BY_SOURCE_TYPE["uploaded_document"]
            reasons.append("document_changed")

    notes = [item for item in _items(source_delta, "lawyer_notes") if _scoreable_text_source(item)]
    if notes:
        source_count += len(notes)
        score += len(notes) * SCORE_BY_SOURCE_TYPE["lawyer_note"]
        reasons.append("lawyer_notes_changed")

    hearing_outcomes = [item for item in _items(source_delta, "hearing_outcomes") if _scoreable_text_source(item)]
    if hearing_outcomes:
        source_count += len(hearing_outcomes)
        score += len(hearing_outcomes) * SCORE_BY_SOURCE_TYPE["hearing_outcome"]
        reasons.append("hearing_outcomes_changed")

    can_refresh = bool(representation_changes or removed_sources or score >= SUBSTANTIAL_BRIEF_UPDATE_SCORE_THRESHOLD)
    if can_refresh:
        return BriefUpdateDecision(
            can_refresh=True,
            status="brief_update_available",
            source_count=source_count,
            score=score,
            reason_codes=_dedupe(reasons),
        )

    if _has_change_class(source_delta, "initial_import_settling"):
        return BriefUpdateDecision(
            can_refresh=False,
            status="initial_import_settling",
            source_count=0,
            score=score,
            reason_codes=_dedupe(reasons),
        )
    if _has_change_class(source_delta, "evidence_pending"):
        return BriefUpdateDecision(
            can_refresh=False,
            status="source_text_pending",
            source_count=0,
            score=score,
            reason_codes=_dedupe(reasons),
        )
    return BriefUpdateDecision(
        can_refresh=False,
        status="clean",
        source_count=0,
        score=score,
        reason_codes=_dedupe(reasons),
    )


def _items(source_delta: dict[str, Any], key: str) -> list[dict[str, Any]]:
    return [item for item in source_delta.get(key) or [] if isinstance(item, dict)]


def _scoreable_document(item: dict[str, Any]) -> bool:
    return str(item.get("change_class") or "") in SCOREABLE_DOCUMENT_CHANGE_CLASSES


def _scoreable_text_source(item: dict[str, Any]) -> bool:
    return str(item.get("change_class") or "") in SCOREABLE_TEXT_CHANGE_CLASSES


def _source_role(item: dict[str, Any]) -> str:
    metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    role = item.get("role") or item.get("source_role") or metadata.get("role")
    if not role and isinstance(metadata.get("contexts"), dict):
        role = metadata["contexts"].get("role")
    return str(role or "other").strip().lower()


def _has_change_class(source_delta: dict[str, Any], change_class: str) -> bool:
    for key in (
        "documents",
        "lawyer_notes",
        "hearing_outcomes",
        "representation_context",
        "court_snapshot_changes",
        "removed_sources",
        "quiet_changes",
    ):
        if any(item.get("change_class") == change_class for item in _items(source_delta, key)):
            return True
    return False


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))
