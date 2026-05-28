"""Legal readiness warnings workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.readiness.dependencies import *


class LegalReadinessWarningsMixin:
    """Internal workflow slice mixed into LegalReadinessService."""

    def _staleness_warnings(self, matter: dict[str, Any]) -> list[str]:
        if not matter.get("cnr_number"):
            return []
        last_checked = self._parse_datetime(matter.get("last_synced_at"))
        status = matter.get("sync_status")
        warnings: list[str] = []
        if not last_checked:
            warnings.append("Court data has never been refreshed.")
        else:
            age_days = (datetime.now(timezone.utc) - last_checked).days
            if age_days >= 7:
                warnings.append(f"Court data was last checked {age_days} days ago.")
        if status in {"refresh_failed", "provider_unavailable"}:
            warnings.append("The last court-data refresh did not complete.")
        return warnings

    def _readiness_warnings(
        self,
        matter: dict[str, Any],
        timeline: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
        snapshot: dict[str, Any] | None,
        source_coverage: dict[str, Any] | None = None,
    ) -> list[str]:
        warnings: list[str] = []
        next_date = self._parse_date(matter.get("next_date"))
        lifecycle_state = self._case_lifecycle_state(matter)
        terminal_lifecycle = lifecycle_state in {"disposed", "abated", "transferred"}
        if not matter.get("next_date") and not terminal_lifecycle:
            warnings.append("Matter has no next listed date.")
        elif matter.get("next_date") and terminal_lifecycle:
            warnings.append(
                "Case is marked disposed but court data still reports a listed date. "
                "Verify any pending IA/application before treating the file as closed."
            )
        elif (
            normalize_court_status(matter.get("status")) == "active"
            and next_date
            and (datetime.now(timezone.utc).date() - next_date).days > 180
        ):
            warnings.append(
                "Last known hearing was over 6 months ago. Court record may be stale "
                "or the matter may have been disposed."
            )
        limitation_date = self._parse_date(matter.get("limitation_date"))
        if limitation_date:
            days_until_limitation = (limitation_date - datetime.now(timezone.utc).date()).days
            if days_until_limitation < 0:
                warnings.append("Limitation date appears overdue. Verify the basis before relying on readiness.")
            elif days_until_limitation <= 30:
                warnings.append(
                    f"Limitation date is {days_until_limitation} day(s) away. "
                    "Verify the basis before relying on readiness."
                )
        if not timeline:
            warnings.append("Matter has no timeline events.")
        if not obligations:
            # Distinguish "extraction not run" from "extraction ran, zero found"
            order_docs = [d for d in documents if d.get("role") == "order" and d.get("parsed_available")]
            if order_docs:
                warnings.append(
                    f"{len(order_docs)} order(s) available but not yet analyzed. Run extraction for better readiness."
                )
            else:
                warnings.append("Matter has no obligation candidates.")
        if not documents:
            warnings.append("Matter has no linked documents.")
        overdue_obligation = self._first_overdue_verified_obligation(obligations)
        if overdue_obligation:
            warnings.append(f"Overdue verified obligation: {self._short_text(overdue_obligation.get('description'))}")
        if matter.get("import_snapshot_id") and not snapshot:
            warnings.append("Matter court source snapshot metadata could not be read.")
        if snapshot and self.is_snapshot_expired(snapshot):
            warnings.append("Matter source snapshot retention has expired.")
        if source_coverage and source_coverage.get("latest_hearing_missing_source"):
            warnings.append("Latest hearing has no order or note. Readiness may be incomplete.")
        warnings.extend(self._practitioner_readiness_warnings(matter, timeline))
        return list(dict.fromkeys(warnings))

    def _practitioner_readiness_warnings(
        self,
        matter: dict[str, Any],
        timeline: list[dict[str, Any]],
    ) -> list[str]:
        text = court_signal_text(
            matter.get("status"),
            matter.get("court_stage"),
            matter.get("current_purpose"),
            matter.get("last_business_text"),
        )
        next_date = self._parse_date(matter.get("next_date"))
        next_date_text = next_date.isoformat() if next_date else None
        warnings: list[str] = []

        if has_compliance_signal(text):
            if next_date_text:
                if self._is_past_readiness_date(next_date):
                    warnings.append(
                        f"Court provider still reports an old compliance listed date ({next_date_text}). Verify the "
                        "latest cause list or registry update, court direction, proof filed, and documents."
                    )
                else:
                    warnings.append(
                        f"Compliance listing on {next_date_text}. Verify the court direction, proof filed, "
                        "and documents before the date."
                    )
            else:
                warnings.append(
                    "Court record shows compliance stage. Verify the direction and proof even though "
                    "no next date is reported."
                )
        if has_part_heard_signal(text):
            if next_date_text:
                if self._is_past_readiness_date(next_date):
                    warnings.append(
                        f"Court provider still reports an old part-heard listed date ({next_date_text}). Verify the "
                        "latest cause list or registry update before preparation."
                    )
                else:
                    warnings.append(
                        f"Part-heard matter listed on {next_date_text}. Prepare continuation from the last "
                        "argument or hearing point."
                    )
            else:
                warnings.append(
                    "Part-heard matter has no next listing. Monitor the cause list and prepare immediately."
                )
        if has_reserved_signal(text) and not next_date_text:
            warnings.append(
                "Judgment/order is reserved. No preparation hearing is listed; monitor pronouncement "
                "and cause-list updates."
            )
        if has_sine_die_signal(text):
            warnings.append("Matter is adjourned sine die. Verify what application or filing is needed to revive it.")

        exparte_event = self._latest_timeline_event_with_signal(timeline, has_exparte_signal)
        if exparte_event and self._has_later_timeline_signal(
            timeline,
            after_event=exparte_event,
            predicate=has_reopened_or_set_aside_signal,
        ):
            exparte_event = None
        if exparte_event:
            event_date = exparte_event.get("event_date")
            date_text = f" on {event_date}" if event_date else ""
            warnings.append(
                f"Ex-parte event recorded{date_text}. If representing the absent side, "
                "review restoration or set-aside steps urgently."
            )
        return warnings

    def _is_past_readiness_date(self, value: date | None) -> bool:
        return bool(value and value < datetime.now(timezone.utc).date())

    def _latest_timeline_event_with_signal(
        self,
        timeline: list[dict[str, Any]],
        predicate: Callable[[Any], bool],
    ) -> dict[str, Any] | None:
        matches = [event for event in timeline if predicate(self._timeline_event_signal_text(event))]
        if not matches:
            return None
        return max(matches, key=lambda event: event.get("event_date") or "")

    def _has_later_timeline_signal(
        self,
        timeline: list[dict[str, Any]],
        *,
        after_event: dict[str, Any],
        predicate: Callable[[Any], bool],
    ) -> bool:
        event_date = str(after_event.get("event_date") or "")
        if not event_date:
            return False
        return any(
            str(candidate.get("event_date") or "") > event_date
            and predicate(self._timeline_event_signal_text(candidate))
            for candidate in timeline
        )

    def _timeline_event_signal_text(self, event: dict[str, Any]) -> str:
        return court_signal_text(
            event.get("title"),
            event.get("description"),
            event.get("business_text"),
            event.get("hearing_note"),
            event.get("note_directions") or [],
        )

    def _case_lifecycle_state(self, matter: dict[str, Any]) -> str:
        lifecycle = matter.get("case_lifecycle") or {}
        if isinstance(lifecycle, dict):
            state = str(lifecycle.get("state") or "").lower()
            if state:
                return state
        if hasattr(lifecycle, "state"):
            state = str(getattr(lifecycle, "state") or "").lower()
            if state:
                return state
        return normalize_court_status(matter.get("status"))

    def _first_overdue_verified_obligation(self, obligations: list[dict[str, Any]]) -> dict[str, Any] | None:
        today = datetime.now(timezone.utc).date()
        overdue = []
        for obligation in obligations:
            review_status = str(obligation.get("review_status") or obligation.get("status") or "").lower()
            if review_status not in {"verified", "edited", "accepted"}:
                continue
            if (obligation.get("lifecycle_status") or "open") not in {
                "open",
                "in_progress",
            }:
                continue
            due_date = self._parse_date(obligation.get("due_date"))
            if due_date and due_date < today:
                overdue.append((due_date, obligation))
        return sorted(overdue, key=lambda item: item[0])[0][1] if overdue else None

    def _source_coverage_summary(
        self,
        timeline: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
    ) -> dict[str, Any]:
        order_documents = [document for document in documents if document.get("role") == "order"]
        orders_analyzed = len(
            [document for document in order_documents if document.get("status") in {"processed", "completed"}]
        )
        unavailable_order_ids = {
            obligation.get("source_order_id")
            for obligation in obligations
            if obligation.get("source_order_id")
            and obligation.get("source_order_pdf_status") in {"unavailable", "failed"}
        }
        orders_missing_pdf = len(unavailable_order_ids)
        hearing_count = len(timeline)
        latest_missing = self._latest_hearing_missing_order_or_note(timeline)
        summary = (
            f"Based on {orders_analyzed} order{'s' if orders_analyzed != 1 else ''} analyzed "
            f"out of {hearing_count} hearing{'s' if hearing_count != 1 else ''}. "
            f"{orders_missing_pdf} order{'s' if orders_missing_pdf != 1 else ''} have no PDF."
        )
        return {
            "summary": summary,
            "orders_analyzed": orders_analyzed,
            "hearings_total": hearing_count,
            "orders_missing_pdf": orders_missing_pdf,
            "order_documents_total": len(order_documents),
            "latest_hearing_missing_source": latest_missing,
        }

    def _latest_hearing_missing_order_or_note(self, timeline: list[dict[str, Any]]) -> bool:
        dated_events = [event for event in timeline if event.get("event_date")]
        if not dated_events:
            return False
        latest = sorted(dated_events, key=lambda event: str(event.get("event_date") or ""))[-1]
        has_order = bool(latest.get("linked_document_id") or latest.get("source_order_id"))
        has_note = (
            bool(latest.get("hearing_note"))
            or latest.get("source_type") in {"lawyer_note", "user_manual"}
            or latest.get("event_type")
            in {
                "hearing_outcome",
                "post_hearing_note",
            }
        )
        return not has_order and not has_note
