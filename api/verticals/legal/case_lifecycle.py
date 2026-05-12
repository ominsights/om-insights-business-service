"""Source-backed lifecycle guardrails for Legal matters."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone, timedelta
from typing import Any

from .models import LegalCaseLifecycleSignal, normalize_court_status

RESTORATION_REVIEW_DAYS = 30

_RESTORED_PATTERNS = (
    "restored",
    "restoration allowed",
    "readmitted",
    "re admitted",
    "re-admitted",
    "relisted",
    "re listed",
    "re-listed",
    "revived",
    "reopened",
)
_STAY_REOPENED_PATTERNS = (
    "stay vacated",
    "vacated stay",
    "stay lifted",
    "stay expired",
    "stay lapsed",
    "stay rejected",
    "stay refused",
    "stay not granted",
)
_DEFAULT_DISMISSAL_PATTERNS = (
    "dismissed for default",
    "dismissed in default",
    "dismissal for default",
    "dismissed for non prosecution",
    "dismissed for non-prosecution",
    "dismissed for want of prosecution",
    "want of prosecution",
)
_DEFAULT_DISMISSAL_SUPPORT_PATTERNS = (
    "called absent",
    "no representation",
    "absence of appellant",
    "appellant absent",
)
_MERITS_DISMISSAL_SUBJECT_PATTERNS = (
    "case dismissed",
    "suit dismissed",
    "appeal dismissed",
    "petition dismissed",
    "complaint dismissed",
)
_DISPOSITION_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("default_dismissal", _DEFAULT_DISMISSAL_PATTERNS),
    ("compromised", ("compromised", "compromise decree", "settled", "settlement", "lok adalat")),
    ("withdrawn", ("withdrawn", "dismissed as withdrawn")),
    ("abated", ("abated", "abatement")),
    ("transferred", ("transferred", "transfer to")),
    ("decreed", ("decreed", "decree passed", "suit decreed")),
    ("allowed", ("appeal allowed", "petition allowed", "suit allowed", "case allowed")),
    ("rejected", ("plaint rejected", "appeal rejected", "petition rejected", "case rejected")),
    ("infructuous", ("infructuous",)),
    ("acquitted", ("acquitted",)),
    ("convicted", ("convicted",)),
    ("discharged", ("discharged",)),
    ("merits_dismissal", ("dismissed on merits", "dismissed after hearing", *_MERITS_DISMISSAL_SUBJECT_PATTERNS)),
)
_TERMINAL_STATES_BY_KIND = {
    "abated": "abated",
    "transferred": "transferred",
}
_ACTIONABLE_DIRECTION_MARKERS = (
    "shall",
    "directed to",
    "is directed",
    "are directed",
    "ordered to",
    "is ordered",
    "are ordered",
    "to deposit",
    "to pay",
    "to file",
    "to furnish",
    "to produce",
    "to serve",
    "to comply",
    "take steps",
    "costs to be paid",
    "pay costs",
)


@dataclass(frozen=True)
class _LifecycleEvidence:
    kind: str
    text: str
    source_ref: str
    event_date: str | None
    priority: int
    confidence: str


def build_case_lifecycle_signal(
    matter: dict[str, Any],
    *,
    timeline: list[dict[str, Any]] | None = None,
    obligations: list[dict[str, Any]] | None = None,
    today: date | None = None,
) -> LegalCaseLifecycleSignal:
    """Derive the lawyer-facing lifecycle state from source-backed matter evidence.

    Priority is intentional: analyzed order/proof text wins, timeline/source
    rows come next, and the provider status field is only a fallback.
    """

    timeline = timeline or []
    obligations = obligations or []
    today = today or datetime.now(timezone.utc).date()

    order_evidence = _order_evidence(obligations, timeline)
    timeline_evidence = _timeline_evidence(timeline)
    provider_evidence = _provider_evidence(matter)
    evidence = sorted(
        [*order_evidence, *timeline_evidence, *provider_evidence],
        key=lambda item: (item.priority, -_date_rank(item.event_date)),
    )
    terminal_evidence = next((item for item in evidence if item.kind), None)
    reopened_date = _latest_reopened_date(timeline)

    if terminal_evidence and reopened_date and _is_after(reopened_date, terminal_evidence.event_date):
        return LegalCaseLifecycleSignal(
            state="active",
            next_action="Case appears restored, relisted, or stay-vacated. Prepare from the latest court listing.",
            urgency="normal",
            confidence="medium",
            source_refs=_dedupe_refs([f"Court timeline, {reopened_date}"]),
        )

    if terminal_evidence:
        return _terminal_signal(terminal_evidence, today=today)

    status = normalize_court_status(matter.get("status"))
    if status == "stayed":
        if reopened_date:
            return LegalCaseLifecycleSignal(
                state="active",
                next_action="Court record or lawyer note indicates the stay was vacated or the matter was relisted. Prepare from the latest listing.",
                urgency="normal",
                confidence="medium",
                source_refs=_dedupe_refs([f"Court timeline, {reopened_date}"]),
            )
        return LegalCaseLifecycleSignal(
            state="stayed",
            next_action="Proceedings are stayed. Monitor for stay vacation or fresh listing.",
            urgency="watch",
            confidence="medium",
            source_refs=_dedupe_refs([_provider_status_ref(matter)]),
        )
    if status == "disposed":
        return LegalCaseLifecycleSignal(
            state="disposed",
            disposition_kind="other",
            next_action="Case is disposed. Check the order to confirm closure or further remedy.",
            urgency="watch",
            confidence="cannot_determine",
            source_refs=_dedupe_refs([_provider_status_ref(matter)]),
        )

    if matter.get("next_date"):
        return LegalCaseLifecycleSignal(
            state="active",
            next_action="Prepare for the next listed hearing.",
            urgency="normal",
            confidence="medium",
            source_refs=_dedupe_refs([_provider_status_ref(matter)]),
        )
    return LegalCaseLifecycleSignal(
        state="active",
        next_action="No next hearing date is in the court record. Sync eCourts or verify listing before preparation.",
        urgency="watch",
        confidence="medium",
        source_refs=_dedupe_refs([_provider_status_ref(matter)]),
    )


def storage_status_for_lifecycle(signal: LegalCaseLifecycleSignal) -> str:
    """Map the richer lifecycle signal back to the stored MatterStatus enum."""

    if signal.state in {"disposed", "abated", "transferred"}:
        return "disposed"
    if signal.state == "stayed":
        return "stayed"
    return "active"


def classify_disposition_kind(text: Any) -> str | None:
    """Return a terminal disposition kind when text describes the case result."""

    return _disposition_kind(text)


def is_pure_disposition_fact(text: Any) -> bool:
    """Return true when text is a case result, not a party obligation."""

    normalized = _normalized_text(text)
    if not classify_disposition_kind(normalized):
        return False
    return not any(marker in normalized for marker in _ACTIONABLE_DIRECTION_MARKERS)


def _order_evidence(
    obligations: list[dict[str, Any]],
    timeline: list[dict[str, Any]],
) -> list[_LifecycleEvidence]:
    order_dates = _order_dates_by_id(timeline)
    fallback_terminal_date = _latest_terminal_timeline_date(timeline)
    evidence: list[_LifecycleEvidence] = []
    for obligation in obligations:
        if str(obligation.get("review_status") or "").lower() == "dismissed":
            continue
        if not _is_order_backed(obligation):
            continue
        text = " ".join(
            str(obligation.get(key) or "")
            for key in ("description", "proof_required", "client_safe_summary")
        )
        kind = _disposition_kind(text)
        if not kind:
            continue
        source_order_id = str(obligation.get("source_order_id") or "").strip()
        event_date = order_dates.get(source_order_id) if source_order_id else None
        event_date = event_date or fallback_terminal_date
        confidence = "high" if str(obligation.get("review_status") or "") in {"verified", "edited"} else "medium"
        evidence.append(
            _LifecycleEvidence(
                kind=kind,
                text=text,
                source_ref=_order_source_ref(obligation),
                event_date=event_date,
                priority=0,
                confidence=confidence,
            )
        )
    return evidence


def _timeline_evidence(timeline: list[dict[str, Any]]) -> list[_LifecycleEvidence]:
    evidence: list[_LifecycleEvidence] = []
    for event in timeline:
        text = _event_text(event)
        kind = _disposition_kind(text)
        if not kind:
            continue
        event_date = _safe_date_string(event.get("event_date"))
        evidence.append(
            _LifecycleEvidence(
                kind=kind,
                text=text,
                source_ref=_timeline_source_ref(event),
                event_date=event_date,
                priority=1,
                confidence="medium",
            )
        )
    return sorted(evidence, key=lambda item: _date_sort_value(item.event_date), reverse=True)


def _provider_evidence(matter: dict[str, Any]) -> list[_LifecycleEvidence]:
    status_text = str(matter.get("status") or "")
    normalized = normalize_court_status(status_text)
    if normalized != "disposed":
        return []
    kind = _disposition_kind(status_text) or "other"
    return [
        _LifecycleEvidence(
            kind=kind,
            text=status_text,
            source_ref=_provider_status_ref(matter),
            event_date=None,
            priority=2,
            confidence="cannot_determine" if kind == "other" else "medium",
        )
    ]


def _terminal_signal(evidence: _LifecycleEvidence, *, today: date) -> LegalCaseLifecycleSignal:
    state = _TERMINAL_STATES_BY_KIND.get(evidence.kind, "disposed")
    deadline_date: str | None = None
    deadline_status: str | None = None
    urgency = "normal"
    next_action = _next_action_for_kind(evidence.kind)
    event_date = _safe_date_string(evidence.event_date)

    if evidence.kind == "default_dismissal" and event_date:
        deadline = date.fromisoformat(event_date) + timedelta(days=RESTORATION_REVIEW_DAYS)
        deadline_date = deadline.isoformat()
        if today > deadline:
            deadline_status = "expired"
            next_action = "Restoration deadline has passed. Confirm closure or review any filed restoration/appeal steps."
        else:
            deadline_status = "upcoming"
            days_left = (deadline - today).days
            urgency = "critical" if days_left <= 7 else "watch"
            next_action = f"Check restoration/readmission steps before {deadline_date}."

    return LegalCaseLifecycleSignal(
        state=state,
        disposition_kind=evidence.kind,  # type: ignore[arg-type]
        event_date=event_date,
        deadline_date=deadline_date,
        deadline_status=deadline_status,  # type: ignore[arg-type]
        next_action=next_action,
        urgency=urgency,  # type: ignore[arg-type]
        confidence=evidence.confidence,  # type: ignore[arg-type]
        source_refs=_dedupe_refs([evidence.source_ref]),
    )


def _next_action_for_kind(kind: str) -> str:
    return {
        "default_dismissal": "Check restoration/readmission steps and whether the limitation window is still open.",
        "merits_dismissal": "Check appeal, review, or certified-copy steps before treating the matter as closed.",
        "decreed": "Check execution, compliance, or appeal steps from the decree.",
        "allowed": "Check compliance, execution, or further appeal steps from the order.",
        "withdrawn": "Confirm liberty to file fresh proceedings before closing the matter.",
        "compromised": "Check compromise terms and proof of compliance before closing the matter.",
        "abated": "Check substitution or revival steps for legal representatives.",
        "transferred": "Track the matter in the receiving court and update the file.",
        "rejected": "Check appeal or correction steps before treating the matter as closed.",
        "infructuous": "Confirm no further client action is required before closing the matter.",
        "acquitted": "Check release/compliance steps and any appeal window.",
        "convicted": "Check sentencing, appeal, and suspension-of-sentence steps.",
        "discharged": "Confirm discharge order and any further proceedings.",
    }.get(kind, "Case is disposed. Check the order to confirm closure or further remedy.")


def _disposition_kind(text: Any) -> str | None:
    normalized = _normalized_text(text)
    if not normalized:
        return None
    if any(pattern in normalized for pattern in _RESTORED_PATTERNS):
        return None
    if "dismiss" in normalized and any(pattern in normalized for pattern in _DEFAULT_DISMISSAL_SUPPORT_PATTERNS):
        return "default_dismissal"
    for kind, patterns in _DISPOSITION_PATTERNS:
        if any(pattern in normalized for pattern in patterns):
            return kind
    return None


def _latest_reopened_date(timeline: list[dict[str, Any]]) -> str | None:
    dates = [
        _safe_date_string(event.get("event_date"))
        for event in timeline
        if any(
            pattern in _normalized_text(_event_text(event))
            for pattern in (*_RESTORED_PATTERNS, *_STAY_REOPENED_PATTERNS)
        )
    ]
    return max((item for item in dates if item), default=None)


def _latest_terminal_timeline_date(timeline: list[dict[str, Any]]) -> str | None:
    dates = [
        _safe_date_string(event.get("event_date"))
        for event in timeline
        if _disposition_kind(_event_text(event))
    ]
    return max((item for item in dates if item), default=None)


def _event_text(event: dict[str, Any]) -> str:
    note_directions = event.get("note_directions") or []
    return " ".join(
        [
            str(event.get(key) or "")
            for key in ("title", "description", "event_type", "hearing_note")
        ]
        + [str(item or "") for item in note_directions]
    )


def _order_dates_by_id(timeline: list[dict[str, Any]]) -> dict[str, str]:
    dates: dict[str, str] = {}
    for event in timeline:
        event_date = _safe_date_string(event.get("event_date"))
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
        obligation.get(key)
        for key in ("source_order_id", "source_document_id", "source_order_document_id")
    ) or "page" in _normalized_text(obligation.get("source_ref"))


def _order_source_ref(obligation: dict[str, Any]) -> str:
    if obligation.get("source_order_document_id"):
        source_ref = str(obligation.get("source_ref") or "").strip()
        return source_ref or f"Order document {obligation['source_order_document_id']}"
    if obligation.get("source_document_id"):
        return str(obligation.get("source_ref") or obligation.get("source_document_id"))
    return str(obligation.get("source_ref") or obligation.get("source_order_id") or "Linked order")


def _timeline_source_ref(event: dict[str, Any]) -> str:
    event_date = _safe_date_string(event.get("event_date"))
    if event_date:
        return f"Court timeline, {event_date}"
    return str(event.get("source_ref") or "Court timeline")


def _provider_status_ref(matter: dict[str, Any]) -> str:
    provider = matter.get("provider") or matter.get("import_provider") or "court data"
    return f"Provider status from {provider}"


def _normalized_text(value: Any) -> str:
    return " ".join(str(value or "").replace("_", " ").replace("-", " ").strip().lower().split())


def _safe_date_string(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return None


def _date_sort_value(value: str | None) -> str:
    return _safe_date_string(value) or "0000-00-00"


def _date_rank(value: str | None) -> int:
    safe_value = _safe_date_string(value)
    if not safe_value:
        return 0
    return date.fromisoformat(safe_value).toordinal()


def _is_after(left: str, right: str | None) -> bool:
    if not right:
        return True
    return _date_sort_value(left) > _date_sort_value(right)


def _dedupe_refs(source_refs: list[str]) -> list[str]:
    return [item for item in dict.fromkeys(ref.strip() for ref in source_refs if ref and ref.strip())]
