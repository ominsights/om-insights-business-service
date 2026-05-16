"""Shared Legal repository helpers.

These functions are persistence-schema helpers shared by the split Legal
repositories. They are intentionally local to the Legal repository package
because provenance/review-state shapes are vertical-specific MongoDB data.
"""

from __future__ import annotations

import re
from typing import Any

from models.verticals.legal import (
    LegalObligationReviewStatus,
    ReviewState,
)


def _truncate_at_word_boundary(value: Any, max_length: int) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) <= max_length:
        return text
    if max_length <= 3:
        return text[:max_length]
    candidate = text[: max_length - 3].rstrip()
    boundary = candidate.rfind(" ")
    if boundary > 0:
        candidate = candidate[:boundary].rstrip()
    return f"{candidate}..." if candidate else text[:max_length]


def _default_provenance(
    *,
    source_type: str,
    snapshot_id: str | None = None,
    source_document_ids: list[str] | None = None,
    source_refs: list[str] | None = None,
    confidence: str | None = None,
    extraction_run_id: str | None = None,
    tool_slug: str | None = None,
) -> dict[str, Any]:
    return {
        "source_type": source_type,
        "confidence": confidence,
        "source_snapshot_id": snapshot_id,
        "source_document_ids": source_document_ids or None,
        "source_refs": source_refs or None,
        "extraction_run_id": extraction_run_id,
        "tool_slug": tool_slug,
        "source_model": None,
        "prompt_version": None,
        "extracted_at": None,
        "metadata": {},
    }


def _review_state_from_provenance(provenance: dict[str, Any] | None) -> str:
    source_type = (provenance or {}).get("source_type")
    if source_type in {"ai_extracted", "ai_enhanced"}:
        return ReviewState.AI_SUGGESTED.value
    return ReviewState.CONFIRMED.value


def _append_unique_strings(existing: list[str] | None, *values: str | None) -> list[str]:
    seen: set[str] = set()
    items: list[str] = []
    for value in [*(existing or []), *values]:
        item = value.strip() if isinstance(value, str) else ""
        if item and item not in seen:
            seen.add(item)
            items.append(item)
    return items


def _normalized_action_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _post_hearing_direction_dedupe_key(
    action: dict[str, Any],
) -> tuple[str, str] | None:
    metadata = action.get("review_metadata") if isinstance(action.get("review_metadata"), dict) else {}
    if action.get("action_type") != "post_hearing_direction":
        return None
    if metadata.get("created_from") != "post_hearing_quick_capture":
        return None
    source_event_id = str(action.get("source_event_id") or "").strip()
    description = _normalized_action_text(action.get("description"))
    if not source_event_id or not description:
        return None
    return (source_event_id, description)


def _obligation_preference_score(action: dict[str, Any]) -> tuple[int, int, str]:
    review_rank = {
        LegalObligationReviewStatus.edited.value: 4,
        LegalObligationReviewStatus.verified.value: 3,
        LegalObligationReviewStatus.cannot_determine.value: 2,
        LegalObligationReviewStatus.unreviewed.value: 1,
    }
    updated_at = action.get("updated_at") or action.get("created_at") or ""
    return (
        review_rank.get(str(action.get("review_status") or ""), 0),
        1 if action.get("proof_document_ids") else 0,
        str(updated_at),
    )


def _dedupe_legacy_post_hearing_directions(
    actions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Hide exact duplicate quick-capture directions left by older note-save behavior."""
    deduped: list[dict[str, Any]] = []
    indexes_by_key: dict[tuple[str, str], int] = {}
    for action in actions:
        key = _post_hearing_direction_dedupe_key(action)
        if key is None:
            deduped.append(action)
            continue
        existing_index = indexes_by_key.get(key)
        if existing_index is None:
            indexes_by_key[key] = len(deduped)
            deduped.append(action)
            continue
        if _obligation_preference_score(action) > _obligation_preference_score(deduped[existing_index]):
            deduped[existing_index] = action
    return deduped
