"""Active, non-terminal practitioner signals for Legal matter lifecycle."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from models.verticals.legal import LegalCaseLifecycleSignal
from services.verticals.legal.policies.case_lifecycle.evidence import (
    event_text,
    latest_reopened_date,
    provider_status_ref,
    timeline_source_ref,
)
from services.verticals.legal.policies.case_lifecycle.text_utils import (
    date_sort_value,
    dedupe_refs,
    is_after,
    safe_date_string,
)
from services.verticals.legal.policies.court_practitioner_signals import (
    court_signal_text,
    has_compliance_signal,
    has_exparte_signal,
    has_part_heard_signal,
    has_reserved_signal,
    has_sine_die_signal,
)


def active_practitioner_signal(
    matter: dict[str, Any],
    timeline: list[dict[str, Any]],
    *,
    today: date | None = None,
) -> LegalCaseLifecycleSignal | None:
    """Return source-backed active warnings before normal hearing preparation."""
    today = today or datetime.now(timezone.utc).date()
    text = court_signal_text(
        matter.get("status"),
        matter.get("court_stage"),
        matter.get("current_purpose"),
        matter.get("last_business_text"),
    )
    next_date = safe_date_string(matter.get("next_date"))
    provider_ref = provider_status_ref(matter)

    if has_compliance_signal(text):
        if next_date:
            if _listed_date_is_past(next_date, today=today):
                next_action = (
                    f"Court provider still reports an old compliance listed date ({next_date}). Verify the latest "
                    "cause list or registry update, the court direction, and proof before preparation."
                )
            else:
                next_action = (
                    f"Compliance listing on {next_date}. Verify the court direction, proof of compliance, "
                    "and filed documents before the date."
                )
        else:
            next_action = (
                "Court record shows compliance stage. Verify the direction " "and proof before relying on readiness."
            )
        return LegalCaseLifecycleSignal(
            state="active",
            next_action=next_action,
            urgency="critical",
            confidence="medium",
            source_refs=dedupe_refs([provider_ref]),
        )

    if has_part_heard_signal(text):
        if next_date:
            if _listed_date_is_past(next_date, today=today):
                next_action = (
                    f"Court provider still reports an old part-heard listed date ({next_date}). Verify the latest "
                    "cause list or registry update before preparation; keep continuation notes ready."
                )
            else:
                next_action = (
                    f"Part-heard matter is listed on {next_date}. Prepare continuation from the last "
                    "argument or hearing point."
                )
        else:
            next_action = (
                "Part-heard matter has no next listing. Monitor the cause list and prepare continuation immediately; "
                "some courts may take it up without much advance notice."
            )
        return LegalCaseLifecycleSignal(
            state="active",
            next_action=next_action,
            urgency="critical",
            confidence="medium",
            source_refs=dedupe_refs([provider_ref]),
        )

    exparte_event = _latest_event_with_signal(timeline, has_exparte_signal)
    if exparte_event:
        event_date = safe_date_string(exparte_event.get("event_date"))
        reopened_after_exparte = latest_reopened_date(timeline)
        if event_date and reopened_after_exparte and is_after(reopened_after_exparte, event_date):
            exparte_event = None
    if exparte_event:
        event_date = safe_date_string(exparte_event.get("event_date"))
        next_action = f"Ex-parte event recorded on {event_date}. " if event_date else "Ex-parte event recorded. "
        next_action += (
            "If representing the absent side, review restoration or set-aside steps urgently; "
            "otherwise prepare ex-parte evidence or proof."
        )
        return LegalCaseLifecycleSignal(
            state="active",
            event_date=event_date,
            next_action=next_action,
            urgency="critical",
            confidence="medium",
            source_refs=dedupe_refs([timeline_source_ref(exparte_event)]),
        )

    if has_reserved_signal(text):
        if not next_date:
            next_action = (
                "Judgment/order is reserved. No preparation hearing is listed; monitor pronouncement "
                "and cause-list updates."
            )
        elif _listed_date_is_past(next_date, today=today):
            next_action = (
                f"Judgment/order is reserved, but the provider still reports an old listed date ({next_date}). "
                "Verify pronouncement and the latest cause-list update before relying."
            )
        else:
            next_action = (
                f"Judgment/order is reserved, but the court record also lists {next_date}. Verify the listing purpose."
            )
        return LegalCaseLifecycleSignal(
            state="active",
            next_action=next_action,
            urgency="watch",
            confidence="medium",
            source_refs=dedupe_refs([provider_ref]),
        )

    if has_sine_die_signal(text):
        if not next_date:
            next_action = (
                "Matter is adjourned sine die. No active hearing date is listed; "
                "verify what application or filing is needed to revive it."
            )
        elif _listed_date_is_past(next_date, today=today):
            next_action = (
                f"Matter is marked adjourned sine die, but the provider still reports an old listed date "
                f"({next_date}). Verify the revival or listing basis before relying."
            )
        else:
            next_action = (
                f"Matter is marked adjourned sine die, but the court record also lists {next_date}. "
                "Verify the revival or listing basis."
            )
        return LegalCaseLifecycleSignal(
            state="active",
            next_action=next_action,
            urgency="watch",
            confidence="medium",
            source_refs=dedupe_refs([provider_ref]),
        )

    return None


def _latest_event_with_signal(
    timeline: list[dict[str, Any]],
    predicate: Any,
) -> dict[str, Any] | None:
    matches = [event for event in timeline if predicate(event_text(event))]
    if not matches:
        return None
    return max(
        matches,
        key=lambda event: date_sort_value(safe_date_string(event.get("event_date"))),
    )


def _listed_date_is_past(value: str, *, today: date) -> bool:
    try:
        return date.fromisoformat(value[:10]) < today
    except ValueError:
        return False
