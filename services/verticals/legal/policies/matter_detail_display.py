"""Deterministic display decisions for the Legal matter detail page."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

LEGAL_MATTER_DETAIL_TABS = {"overview", "timeline", "obligations", "readiness"}


def build_matter_detail_primary_action(
    matter: dict[str, Any],
    *,
    timeline_events: list[dict[str, Any]] | None = None,
    latest_readiness_packet: dict[str, Any] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Build the BS-owned primary action ladder for matter detail.

    This is a deterministic matter-state decision. It deliberately avoids AI
    inference and does not mutate page state; the UI decides when a user click
    navigates or switches tabs.
    """

    today = today or datetime.now(timezone.utc).date()
    matter_id = str(matter.get("matter_id") or "").strip()
    matter_route = f"/my/business/vertical/legal/matters/{matter_id}" if matter_id else None
    obligation_summary = _dict_value(matter.get("obligation_summary"))
    lifecycle = _dict_value(matter.get("case_lifecycle"))
    days_to_listing = _days_to_listing(matter.get("next_date"), today=today)

    if int(matter.get("unreviewed_change_signal_count") or 0) > 0:
        return _action(
            "review_court_updates",
            "Review court updates",
            route=matter_route,
            target_tab="overview",
        )

    if int(obligation_summary.get("candidates") or 0) > 0:
        return _action(
            "review_directions",
            "Review directions",
            route=matter_route,
            target_tab="obligations",
        )

    if days_to_listing == 0 and not _has_hearing_note_for_date(timeline_events or [], matter.get("next_date")):
        return _action(
            "capture_outcome",
            "Capture outcome",
            route=matter_route,
            target_tab="timeline",
        )

    if days_to_listing is not None and 0 <= days_to_listing <= 3 and not latest_readiness_packet:
        return _action(
            "prepare_for_hearing",
            "Prepare for hearing",
            route=matter_route,
            target_tab="readiness",
        )

    if _sync_stale_for_listing(matter, days_to_listing, today=today):
        if not str(matter.get("cnr_number") or "").strip():
            return _action(
                "sync_court_record",
                "Sync court record",
                route=matter_route,
                disabled=True,
                reason="CNR required to sync court record.",
            )
        return _action("sync_court_record", "Sync court record", route=matter_route)

    if _is_terminal_matter(matter, lifecycle):
        return _action("view_timeline", "View timeline", route=matter_route, target_tab="timeline")

    return _action(
        "ask_ai",
        "Ask about this matter",
        route="/my/chat",
        query_params={
            "matter_id": matter_id,
            "matter_title": matter.get("title"),
            "linked_documents": len(matter.get("linked_document_ids") or []),
        },
    )


def build_matter_detail_summary_line(matter: dict[str, Any]) -> str | None:
    """Build the optional BS-owned one-line matter summary."""

    obligation_summary = _dict_value(matter.get("obligation_summary"))
    lifecycle = _dict_value(matter.get("case_lifecycle"))
    parts: list[str] = []

    status_label = _matter_status_label(matter, lifecycle)
    if status_label:
        parts.append(f"{status_label} matter")

    candidates = int(obligation_summary.get("candidates") or 0)
    if candidates:
        parts.append(f"{candidates} direction{'s' if candidates != 1 else ''} to review")

    confirmed = int(obligation_summary.get("confirmed") or 0)
    if confirmed:
        parts.append(f"{confirmed} confirmed direction{'s' if confirmed != 1 else ''}")

    order_count = _linked_order_count(matter)
    if order_count:
        parts.append(f"{order_count} order{'s' if order_count != 1 else ''} linked")

    checked_label = _checked_label(matter.get("last_synced_at"))
    if checked_label:
        parts.append(checked_label)

    if not parts:
        return None
    if len(parts) == 1 and parts[0] == "Active matter":
        return None
    return ", ".join(parts)


def _action(
    key: str,
    label: str,
    *,
    route: str | None = None,
    query_params: dict[str, Any] | None = None,
    target_tab: str | None = None,
    disabled: bool = False,
    reason: str | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "route": route,
        "query_params": _compact_query_params(query_params),
        "target_tab": target_tab if target_tab in LEGAL_MATTER_DETAIL_TABS else None,
        "disabled": disabled,
        "reason": reason if disabled else None,
    }


def _compact_query_params(query_params: dict[str, Any] | None) -> dict[str, Any] | None:
    if not query_params:
        return None
    compacted = {key: value for key, value in query_params.items() if value is not None and value != ""}
    return compacted or None


def _dict_value(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _parse_iso_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            return None


def _days_to_listing(value: Any, *, today: date) -> int | None:
    listed = _parse_iso_date(value)
    if not listed:
        return None
    return (listed - today).days


def _has_hearing_note_for_date(timeline_events: list[dict[str, Any]], listed_date: Any) -> bool:
    target = _parse_iso_date(listed_date)
    if not target:
        return False
    for event in timeline_events:
        event_date = _parse_iso_date(event.get("event_date"))
        if event_date != target:
            continue
        if str(event.get("hearing_note") or "").strip():
            return True
        if str(event.get("hearing_outcome") or "").strip():
            return True
    return False


def _sync_stale_for_listing(matter: dict[str, Any], days_to_listing: int | None, *, today: date) -> bool:
    if days_to_listing is None or days_to_listing < 0 or days_to_listing > 3:
        return False
    if matter.get("sync_status") == "refresh_requested":
        return False
    last_synced = _parse_iso_date(matter.get("last_synced_at"))
    if not last_synced:
        return True
    return (today - last_synced).days >= 3


def _is_terminal_matter(matter: dict[str, Any], lifecycle: dict[str, Any]) -> bool:
    state = str(lifecycle.get("state") or matter.get("status") or "").lower()
    return state in {"disposed", "abated", "transferred"}


def _matter_status_label(matter: dict[str, Any], lifecycle: dict[str, Any]) -> str | None:
    state = str(lifecycle.get("state") or matter.get("status") or "").lower()
    if state == "active":
        return "Active"
    if state == "stayed":
        return "Stayed"
    if state in {"abated", "transferred"}:
        return state.title()
    if state == "disposed":
        disposition = str(lifecycle.get("disposition_kind") or "").lower()
        labels = {
            "default_dismissal": "Dismissed for default",
            "merits_dismissal": "Dismissed",
            "decreed": "Decreed",
            "allowed": "Allowed",
            "withdrawn": "Withdrawn",
            "compromised": "Compromised",
            "rejected": "Rejected",
            "infructuous": "Infructuous",
            "acquitted": "Acquitted",
            "convicted": "Convicted",
            "discharged": "Discharged",
        }
        return labels.get(disposition, "Disposed")
    return None


def _linked_order_count(matter: dict[str, Any]) -> int:
    count = 0
    for link in matter.get("linked_document_links") or []:
        if isinstance(link, dict) and str(link.get("role") or "").lower() == "order":
            count += 1
    if count:
        return count
    return 0


def _checked_label(value: Any) -> str | None:
    checked = _parse_iso_date(value)
    if not checked:
        return None
    age = (datetime.now(timezone.utc).date() - checked).days
    if age <= 0:
        return "checked today"
    if age == 1:
        return "checked yesterday"
    return f"checked {age} days ago"
