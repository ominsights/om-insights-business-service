"""Source evidence extraction for Legal matter lifecycle signals."""

from __future__ import annotations

from typing import Any

from models.verticals.legal import normalize_court_status
from services.verticals.legal.policies.case_lifecycle.disposition import (
    RESTORED_PATTERNS,
    STAY_REOPENED_PATTERNS,
    disposition_kind,
)
from services.verticals.legal.policies.case_lifecycle.text_utils import (
    date_sort_value,
    normalized_text,
    safe_date_string,
)
from services.verticals.legal.policies.court_practitioner_signals import court_signal_text
from services.verticals.legal.policies.case_lifecycle.types import LifecycleEvidence


def order_evidence(
    obligations: list[dict[str, Any]],
    timeline: list[dict[str, Any]],
) -> list[LifecycleEvidence]:
    """Return terminal evidence from order-backed obligations."""
    order_dates = _order_dates_by_id(timeline)
    fallback_terminal_date = latest_terminal_timeline_date(timeline)
    evidence: list[LifecycleEvidence] = []
    for obligation in obligations:
        if str(obligation.get("review_status") or "").lower() == "dismissed":
            continue
        if not _is_order_backed(obligation):
            continue
        text = " ".join(
            str(obligation.get(key) or "") for key in ("description", "proof_required", "client_safe_summary")
        )
        kind = disposition_kind(text)
        if not kind:
            continue
        source_order_id = str(obligation.get("source_order_id") or "").strip()
        event_date = order_dates.get(source_order_id) if source_order_id else None
        event_date = event_date or fallback_terminal_date
        confidence = "high" if str(obligation.get("review_status") or "") in {"verified", "edited"} else "medium"
        evidence.append(
            LifecycleEvidence(
                kind=kind,
                text=text,
                source_ref=order_source_ref(obligation),
                event_date=event_date,
                priority=0,
                confidence=confidence,
            )
        )
    return evidence


def timeline_evidence(timeline: list[dict[str, Any]]) -> list[LifecycleEvidence]:
    """Return terminal evidence from timeline text."""
    evidence: list[LifecycleEvidence] = []
    for event in timeline:
        text = event_text(event)
        kind = disposition_kind(text)
        if not kind:
            continue
        event_date = safe_date_string(event.get("event_date"))
        evidence.append(
            LifecycleEvidence(
                kind=kind,
                text=text,
                source_ref=timeline_source_ref(event),
                event_date=event_date,
                priority=1,
                confidence="medium",
            )
        )
    return sorted(evidence, key=lambda item: date_sort_value(item.event_date), reverse=True)


def provider_evidence(matter: dict[str, Any]) -> list[LifecycleEvidence]:
    """Return low-confidence evidence from provider status when no source text exists."""
    status_text = str(matter.get("status") or "")
    normalized = normalize_court_status(status_text)
    if normalized != "disposed":
        return []
    text = court_signal_text(
        status_text,
        matter.get("court_stage"),
        matter.get("current_purpose"),
        matter.get("last_business_text"),
    )
    kind = disposition_kind(text) or disposition_kind(status_text) or "other"
    return [
        LifecycleEvidence(
            kind=kind,
            text=text or status_text,
            source_ref=provider_status_ref(matter),
            event_date=None,
            priority=2,
            confidence="cannot_determine" if kind == "other" else "medium",
        )
    ]


def latest_reopened_date(timeline: list[dict[str, Any]]) -> str | None:
    """Return latest date indicating a disposed/stayed matter reopened."""
    dates = [
        safe_date_string(event.get("event_date"))
        for event in timeline
        if any(
            pattern in normalized_text(event_text(event)) for pattern in (*RESTORED_PATTERNS, *STAY_REOPENED_PATTERNS)
        )
    ]
    return max((item for item in dates if item), default=None)


def latest_terminal_timeline_date(timeline: list[dict[str, Any]]) -> str | None:
    """Return latest date whose timeline event itself carries terminal wording."""
    dates = [safe_date_string(event.get("event_date")) for event in timeline if disposition_kind(event_text(event))]
    return max((item for item in dates if item), default=None)


def event_text(event: dict[str, Any]) -> str:
    """Combine the timeline text fields that may contain court business text."""
    note_directions = event.get("note_directions") or []
    return " ".join(
        [str(event.get(key) or "") for key in ("title", "description", "event_type", "hearing_note")]
        + [str(item or "") for item in note_directions]
    )


def order_source_ref(obligation: dict[str, Any]) -> str:
    """Return the strongest source label for an order-backed obligation."""
    if obligation.get("source_order_document_id"):
        source_ref = str(obligation.get("source_ref") or "").strip()
        return source_ref or f"Order document {obligation['source_order_document_id']}"
    if obligation.get("source_document_id"):
        return str(obligation.get("source_ref") or obligation.get("source_document_id"))
    return str(obligation.get("source_ref") or obligation.get("source_order_id") or "Linked order")


def timeline_source_ref(event: dict[str, Any]) -> str:
    """Return a stable source reference for a timeline event."""
    event_date = safe_date_string(event.get("event_date"))
    if event_date:
        return f"Court timeline, {event_date}"
    return str(event.get("source_ref") or "Court timeline")


def provider_status_ref(matter: dict[str, Any]) -> str:
    """Return a stable source reference for current provider status."""
    provider = matter.get("provider") or matter.get("import_provider") or "court data"
    return f"Provider status from {provider}"


def _order_dates_by_id(timeline: list[dict[str, Any]]) -> dict[str, str]:
    dates: dict[str, str] = {}
    for event in timeline:
        event_date = safe_date_string(event.get("event_date"))
        if not event_date:
            continue
        ids = [event.get("source_order_id"), *(event.get("source_order_ids") or [])]
        for order_id in ids:
            key = str(order_id or "").strip()
            if key:
                dates.setdefault(key, event_date)
    return dates


def _is_order_backed(obligation: dict[str, Any]) -> bool:
    return any(
        obligation.get(key) for key in ("source_order_id", "source_document_id", "source_order_document_id")
    ) or "page" in normalized_text(obligation.get("source_ref"))
