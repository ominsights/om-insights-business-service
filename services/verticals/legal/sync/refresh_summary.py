"""Deterministic lawyer-facing summary for court refresh results."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from models.verticals.legal import LegalCourtRefreshSummary
from services.verticals.legal.sync.source_diff import LegalCourtSourceDelta


def build_refresh_summary(
    *,
    deltas: list[LegalCourtSourceDelta],
    last_checked: datetime | None,
    fresh_as_of: datetime | None = None,
    diff_base_snapshot_id: str | None,
    fresh_snapshot_id: str | None,
    baseline_reset: bool = False,
) -> LegalCourtRefreshSummary:
    """Build one deterministic sentence for the check-updates result.

    The UI should show this as toast text only. It is not an AI summary and it
    does not attempt legal interpretation; it simply translates classified raw
    source deltas into the answer lawyers ask for: "what changed since my last
    check?"
    """

    fresh_as_of = fresh_as_of or datetime.now(timezone.utc)
    review_deltas = [delta for delta in deltas if delta.materiality == "review_signal"]
    material_deltas = [delta for delta in deltas if delta.materiality in {"matter_update", "review_signal"}]
    if baseline_reset:
        headline = "Fresh court record checked. Baseline was reset."
    elif not review_deltas:
        headline = "Fresh court record checked. No reviewable court updates found."
    else:
        headline = _headline_for_review_deltas(review_deltas)
    return LegalCourtRefreshSummary(
        headline=headline,
        material_changes=len(material_deltas),
        review_signal_count=len(review_deltas),
        last_checked=last_checked,
        fresh_as_of=fresh_as_of,
        diff_base_snapshot_id=diff_base_snapshot_id,
        fresh_snapshot_id=fresh_snapshot_id,
    )


def _headline_for_review_deltas(deltas: list[LegalCourtSourceDelta]) -> str:
    counts = _kind_counts(deltas)
    fragments: list[str] = []
    hearing_count = counts.get("new_timeline_events", 0)
    if hearing_count:
        fragments.append(_plural(hearing_count, "new hearing", "new hearings"))
    order_count = counts.get("new_order_records", 0)
    if order_count:
        fragments.append(_plural(order_count, "new order", "new orders"))
    order_content_count = counts.get("order_content_changed", 0)
    if order_content_count:
        fragments.append(_plural(order_content_count, "changed order", "changed orders"))
    application_count = counts.get("new_application_records", 0)
    if application_count:
        fragments.append(_plural(application_count, "IA/application update", "IA/application updates"))
    registry_count = counts.get("registry_defect_update", 0)
    if registry_count:
        fragments.append(_plural(registry_count, "registry update", "registry updates"))
    process_count = counts.get("process_service_update", 0)
    if process_count:
        fragments.append(_plural(process_count, "process/service update", "process/service updates"))
    notice_count = counts.get("notice_update", 0)
    if notice_count:
        fragments.append(_plural(notice_count, "notice update", "notice updates"))

    next_date_delta = _first_delta(deltas, "next_date_changed") or _first_delta(deltas, "next_date_cleared")
    if next_date_delta:
        fragments.append(_next_date_fragment(next_date_delta))
    if counts.get("status_changed"):
        fragments.append("case status changed")
    if counts.get("bench_changed"):
        fragments.append("bench changed")
    if counts.get("last_hearing_changed"):
        fragments.append("last hearing updated")

    if not fragments:
        fragments.append(_plural(len(deltas), "court update", "court updates"))
    headline = ", ".join(fragments[:4])
    if len(fragments) > 4:
        headline = f"{headline}, and {len(fragments) - 4} more"
    return f"{headline}."


def _kind_counts(deltas: list[LegalCourtSourceDelta]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for delta in deltas:
        if not delta.signal_kind:
            continue
        counts[delta.signal_kind] = counts.get(delta.signal_kind, 0) + 1
    return counts


def _first_delta(deltas: list[LegalCourtSourceDelta], signal_kind: str) -> LegalCourtSourceDelta | None:
    for delta in deltas:
        if delta.signal_kind == signal_kind:
            return delta
    return None


def _next_date_fragment(delta: LegalCourtSourceDelta) -> str:
    if delta.signal_kind == "next_date_cleared":
        return "next date no longer reported"
    value = _extract_value(delta.new_value)
    date_text = _display_date(value)
    return f"next date moved to {date_text}" if date_text else "next date changed"


def _extract_value(value: Any) -> Any:
    if isinstance(value, dict):
        if "value" in value:
            return value["value"]
        if len(value) == 1:
            return next(iter(value.values()))
    return value


def _display_date(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = date.fromisoformat(text[:10])
    except ValueError:
        return text
    return parsed.strftime("%d %b").lstrip("0")


def _plural(count: int, singular: str, plural: str) -> str:
    label = singular if count == 1 else plural
    return f"{count} {label}"
