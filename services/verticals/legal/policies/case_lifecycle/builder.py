"""Main Legal case lifecycle signal builder."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from models.verticals.legal import LegalCaseLifecycleSignal, normalize_court_status
from services.verticals.legal.policies.case_lifecycle.active_signals import (
    active_practitioner_signal,
)
from services.verticals.legal.policies.case_lifecycle.disposition import (
    next_action_for_kind,
)
from services.verticals.legal.policies.case_lifecycle.evidence import (
    latest_reopened_date,
    order_evidence,
    provider_evidence,
    provider_status_ref,
    timeline_evidence,
)
from services.verticals.legal.policies.case_lifecycle.text_utils import (
    date_rank,
    dedupe_refs,
    safe_date_string,
)
from services.verticals.legal.policies.case_lifecycle.types import LifecycleEvidence

RESTORATION_REVIEW_DAYS = 30
_TERMINAL_STATES_BY_KIND = {
    "abated": "abated",
    "transferred": "transferred",
}


def build_case_lifecycle_signal(
    matter: dict[str, Any],
    *,
    timeline: list[dict[str, Any]] | None = None,
    obligations: list[dict[str, Any]] | None = None,
    today: date | None = None,
) -> LegalCaseLifecycleSignal:
    """Derive the lawyer-facing lifecycle state from source-backed evidence.

    Provider/current matter status is the primitive. Source-backed order,
    obligation, and timeline text can refine terminal details only after the
    current status is already terminal.
    """
    timeline = timeline or []
    obligations = obligations or []
    today = today or datetime.now(timezone.utc).date()

    status = normalize_court_status(matter.get("status"))
    reopened_date = latest_reopened_date(timeline)

    if status == "stayed":
        if reopened_date:
            return LegalCaseLifecycleSignal(
                state="active",
                next_action=(
                    "Court record or lawyer note indicates the stay was vacated or the matter was relisted. "
                    "Prepare from the latest listing."
                ),
                urgency="normal",
                confidence="medium",
                source_refs=dedupe_refs([f"Court timeline, {reopened_date}"]),
            )
        return LegalCaseLifecycleSignal(
            state="stayed",
            next_action="Proceedings are stayed. Monitor for stay vacation or fresh listing.",
            urgency="watch",
            confidence="medium",
            source_refs=dedupe_refs([provider_status_ref(matter)]),
        )

    if status == "disposed":
        evidence = sorted(
            [
                *order_evidence(obligations, timeline),
                *timeline_evidence(timeline),
                *provider_evidence(matter),
            ],
            key=lambda item: (item.priority, -date_rank(item.event_date)),
        )
        terminal_evidence = next((item for item in evidence if item.kind), None)
        if terminal_evidence:
            return _terminal_signal_with_listing_context(
                _terminal_signal(terminal_evidence, today=today),
                matter,
            )
        return _terminal_signal_with_listing_context(
            LegalCaseLifecycleSignal(
                state="disposed",
                disposition_kind="other",
                next_action="Case is disposed. Check the order to confirm closure or further remedy.",
                urgency="watch",
                confidence="cannot_determine",
                source_refs=dedupe_refs([provider_status_ref(matter)]),
            ),
            matter,
        )

    practitioner_signal = active_practitioner_signal(matter, timeline)
    if practitioner_signal:
        return practitioner_signal

    if matter.get("next_date"):
        return LegalCaseLifecycleSignal(
            state="active",
            next_action="Prepare for the next listed hearing.",
            urgency="normal",
            confidence="medium",
            source_refs=dedupe_refs([provider_status_ref(matter)]),
        )
    return LegalCaseLifecycleSignal(
        state="active",
        next_action="No next hearing date is in the court record. Sync eCourts or verify listing before preparation.",
        urgency="watch",
        confidence="medium",
        source_refs=dedupe_refs([provider_status_ref(matter)]),
    )


def _terminal_signal(
    evidence: LifecycleEvidence, *, today: date
) -> LegalCaseLifecycleSignal:
    state = _TERMINAL_STATES_BY_KIND.get(evidence.kind, "disposed")
    deadline_date: str | None = None
    deadline_status: str | None = None
    urgency = "normal"
    next_action = next_action_for_kind(evidence.kind)
    event_date = safe_date_string(evidence.event_date)

    if evidence.kind == "default_dismissal" and event_date:
        deadline = date.fromisoformat(event_date) + timedelta(
            days=RESTORATION_REVIEW_DAYS
        )
        deadline_date = deadline.isoformat()
        if today > deadline:
            deadline_status = "expired"
            next_action = (
                "Restoration deadline has passed. Confirm closure or review "
                "any filed restoration/appeal steps."
            )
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
        source_refs=dedupe_refs([evidence.source_ref]),
    )


def _terminal_signal_with_listing_context(
    signal: LegalCaseLifecycleSignal,
    matter: dict[str, Any],
) -> LegalCaseLifecycleSignal:
    next_date = safe_date_string(matter.get("next_date"))
    if not next_date:
        return signal
    suffix = (
        f"Court still shows a listed date ({next_date}); verify any pending IA/application "
        "and prepare for that listing."
    )
    if suffix in signal.next_action:
        return signal
    next_action = f"{signal.next_action} {suffix}"
    if len(next_action) > 300:
        next_action = suffix[:300]
    return signal.model_copy(update={"next_action": next_action})
