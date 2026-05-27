"""Court-change signal summaries for Legal matter source packets."""

from __future__ import annotations

from typing import Any

SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1}
CORE_FACT_SIGNAL_KINDS = {
    "acts_sections_changed",
    "bench_changed",
    "case_type_changed",
    "caveat_update",
    "cause_list_update",
    "connected_matter_update",
    "court_changed",
    "criminal_context_update",
    "filed_document_update",
    "last_business_changed",
    "last_hearing_changed",
    "legal_provisions_changed",
    "lower_court_context_update",
    "new_application_records",
    "new_order_pdf_available",
    "new_order_records",
    "new_timeline_events",
    "next_date_changed",
    "next_date_cleared",
    "notice_update",
    "parties_changed",
    "process_service_update",
    "purpose_changed",
    "registry_defect_update",
    "stage_changed",
    "status_changed",
}
RESEARCH_SUGGESTION_KINDS = {
    "new_legal_issue",
    "provider_analysis_update",
}


def summary_relevant_court_signals(
    signals: list[dict[str, Any]],
    *,
    max_medium: int = 4,
) -> list[dict[str, Any]]:
    """Return compact high-value court signals for summary refresh packets."""

    compact = [_compact_signal(signal) for signal in signals if isinstance(signal, dict)]
    compact = [signal for signal in compact if signal]
    compact.sort(
        key=lambda item: (
            SEVERITY_ORDER.get(str(item.get("severity") or "").lower(), 0),
            int(item.get("materiality_score") or 0),
            str(item.get("detected_at") or item.get("created_at") or ""),
        ),
        reverse=True,
    )
    result: list[dict[str, Any]] = []
    medium_count = 0
    for signal in compact:
        severity = str(signal.get("severity") or "").lower()
        if severity in {"critical", "high"}:
            result.append(signal)
            continue
        if severity == "medium" and medium_count < max_medium:
            result.append(signal)
            medium_count += 1
    return result


def court_refresh_mode_from_delta(source_delta: dict[str, Any]) -> str:
    """Classify the user-triggered refresh route for lawyer-visible behavior."""

    if not _has_delta(source_delta):
        return "no_new_sources"
    signals = _court_signals_from_delta(source_delta)
    if any(_is_core_fact_signal(signal) for signal in signals):
        return "court_refresh_required"
    if any(_is_research_suggestion_signal(signal) for signal in signals):
        return "research_refresh_suggested"
    return "enrichment"


def court_signal_count(source_delta: dict[str, Any]) -> int:
    return len(_court_signals_from_delta(source_delta))


def highest_signal_severity(source_delta: dict[str, Any]) -> str | None:
    highest = None
    highest_rank = 0
    for signal in _court_signals_from_delta(source_delta):
        severity = str(signal.get("severity") or "").lower()
        rank = SEVERITY_ORDER.get(severity, 0)
        if rank > highest_rank:
            highest = severity
            highest_rank = rank
    return highest


def _compact_signal(signal: dict[str, Any]) -> dict[str, Any]:
    source_refs = signal.get("source_refs") if isinstance(signal.get("source_refs"), list) else []
    return {
        key: value
        for key, value in {
            "change_id": signal.get("change_id"),
            "change_kind": signal.get("change_kind"),
            "title": signal.get("title"),
            "description": _truncate(signal.get("description"), 600),
            "severity": signal.get("severity"),
            "urgency": signal.get("urgency"),
            "materiality_score": signal.get("materiality_score"),
            "action_hint": _truncate(signal.get("action_hint"), 300),
            "reason_codes": signal.get("reason_codes") or [],
            "source_refs": source_refs[:8],
            "resolution_key": signal.get("resolution_key"),
            "detected_at": signal.get("detected_at") or signal.get("created_at"),
            "review_by": signal.get("review_by"),
            "suggested_research_query": signal.get("suggested_research_query"),
        }.items()
        if value not in (None, "", [], {})
    }


def _has_delta(source_delta: dict[str, Any]) -> bool:
    return any(
        source_delta.get(key)
        for key in ("documents", "lawyer_notes", "court_snapshot_changes", "removed_sources")
    )


def _court_signals_from_delta(source_delta: dict[str, Any]) -> list[dict[str, Any]]:
    signals: list[dict[str, Any]] = []
    for change in source_delta.get("court_snapshot_changes") or []:
        if isinstance(change, dict):
            signals.extend([signal for signal in change.get("change_signals") or [] if isinstance(signal, dict)])
    return signals


def _is_core_fact_signal(signal: dict[str, Any]) -> bool:
    return str(signal.get("change_kind") or "") in CORE_FACT_SIGNAL_KINDS


def _is_research_suggestion_signal(signal: dict[str, Any]) -> bool:
    if signal.get("suggested_research_query"):
        return True
    return str(signal.get("change_kind") or "") in RESEARCH_SUGGESTION_KINDS


def _truncate(value: Any, limit: int) -> str | None:
    text = " ".join(str(value or "").strip().split())
    if not text:
        return None
    return text[:limit]
