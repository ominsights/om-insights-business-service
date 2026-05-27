"""eCourts hearing timeline normalization.

Provider hearing history arrives in several incompatible shapes. This mixin owns
only the merge/synthesis rules that turn those shapes into timeline drafts.
"""

from __future__ import annotations

from hashlib import sha256
from typing import Any

from models.verticals.legal import LegalCourtOrderDraft, LegalTimelineEventDraft
from services.verticals.legal.policies.timeline_intelligence import (
    classify_timeline_context,
)

TIMELINE_TITLE_LIMIT = 240
TIMELINE_DESCRIPTION_LIMIT = 2000
TIMELINE_BUSINESS_TEXT_LIMIT = 2000
TIMELINE_COURT_OFFICER_LIMIT = 240
TIMELINE_PURPOSE_LIMIT = 180
TIMELINE_DATE_LIMIT = 40
TIMELINE_SOURCE_EXCERPT_LIMIT = 1000


class EcourtsIndiaTimelineMixin:
    """Timeline methods used by the eCourts normalizer."""

    def _timeline_events(self, data: dict[str, Any]) -> list[LegalTimelineEventDraft]:
        """Normalize hearing history without trusting one provider field shape.

        eCourts-style providers commonly expose both a compact listing history
        and a richer "business on date" proceeding note. The rich note is what
        lawyers care about, but compact rows often carry cleaner purpose/judge
        fields. Merge by hearing date and fall back gracefully when either side
        is absent.
        """
        rich_source_key, rich_entries = self._first_list_with_key(
            data,
            [
                "businessOnDateEntries",
                "business_on_date_entries",
                "businessOnDateDetails",
                "business_on_date_details",
                "businessDetails",
                "dailyProceedings",
                "proceedings",
            ],
        )
        compact_source_key, compact_entries = self._first_list_with_key(
            data,
            [
                "historyOfCaseHearings",
                "case_history_details",
                "caseHistoryDetails",
                "hearingHistory",
                "hearing_history",
                "history",
                "caseHistory",
            ],
        )
        compact_by_date: dict[str, tuple[int, dict[str, Any]]] = {}
        for compact_index, item in enumerate(compact_entries):
            if not isinstance(item, dict):
                continue
            date_key = self._timeline_event_date(item, rich=False)
            if date_key and date_key not in compact_by_date:
                compact_by_date[date_key] = (compact_index, item)

        events: list[LegalTimelineEventDraft] = []
        rich_dates: set[str] = set()
        for index, item in enumerate(rich_entries):
            if not isinstance(item, dict):
                continue
            event_date = self._timeline_event_date(item, rich=True)
            if event_date:
                rich_dates.add(event_date)
            compact_pair = compact_by_date.get(event_date or "")
            compact_index = compact_pair[0] if compact_pair else None
            compact = compact_pair[1] if compact_pair else None
            event = self._timeline_from_hearing_pair(
                data=data,
                rich=item,
                compact=compact,
                index=index,
                source_family="business_on_date",
                rich_source_key=rich_source_key,
                compact_source_key=compact_source_key,
                compact_index=compact_index,
            )
            if event:
                events.append(event)

        for index, item in enumerate(compact_entries):
            if not isinstance(item, dict):
                continue
            event_date = self._timeline_event_date(item, rich=False)
            if event_date and event_date in rich_dates:
                continue
            event = self._timeline_from_hearing_pair(
                data=data,
                rich=None,
                compact=item,
                index=index,
                source_family="hearing_history",
                rich_source_key=None,
                compact_source_key=compact_source_key,
                compact_index=index,
            )
            if event:
                events.append(event)
        return events

    def _timeline_from_hearing_pair(
        self,
        *,
        data: dict[str, Any],
        rich: dict[str, Any] | None,
        compact: dict[str, Any] | None,
        index: int,
        source_family: str,
        rich_source_key: str | None,
        compact_source_key: str | None,
        compact_index: int | None,
    ) -> LegalTimelineEventDraft | None:
        primary = rich or compact
        if not primary:
            return None
        event_date = self._timeline_event_date(primary, rich=rich is not None)
        compact_date = self._timeline_event_date(compact or {}, rich=False)
        if not event_date:
            event_date = compact_date
        business_text = self._limit_text(
            self._first_present(
                rich or {},
                [
                    "business",
                    "businessText",
                    "business_text",
                    "proceeding",
                    "proceedingText",
                    "description",
                    "remarks",
                    "order",
                    "orderText",
                    "dailyOrder",
                    "hearingOutcome",
                ],
            ),
            TIMELINE_BUSINESS_TEXT_LIMIT,
        )
        purpose = self._limit_text(
            self._first_present(
                {**(compact or {}), **(rich or {})},
                [
                    "purposeOfListing",
                    "purpose_of_hearing",
                    "purpose",
                    "nextPurpose",
                    "next_purpose",
                    "stage",
                    "stageOfCase",
                    "status",
                ],
            ),
            TIMELINE_PURPOSE_LIMIT,
        )
        next_purpose = self._limit_text(
            self._specific_court_value(
                {**(compact or {}), **(rich or {})},
                [
                    "nextPurpose",
                    "next_purpose",
                    "purposeOfListing",
                    "purpose_of_hearing",
                    "purpose",
                    "stage",
                    "stageOfCase",
                ],
            ),
            TIMELINE_PURPOSE_LIMIT,
        )
        judge = self._limit_text(
            self._first_present(
                {**(compact or {}), **(rich or {})},
                [
                    "courtOf",
                    "court_of",
                    "judge",
                    "judgeName",
                    "judge_name",
                    "bench",
                    "coram",
                    "presidingOfficer",
                ],
            ),
            TIMELINE_COURT_OFFICER_LIMIT,
        )
        next_hearing_date = self._limit_text(
            self._first_present(
                {**(rich or {}), **(compact or {})},
                [
                    "nextHearingDate",
                    "next_hearing_date",
                    "nextDate",
                    "next_date",
                    "dateNextList",
                    "hearingDate",
                ],
            ),
            TIMELINE_DATE_LIMIT,
        )
        title = self._limit_text(
            purpose or self._derive_purpose_from_business(business_text or "") or "Court hearing",
            TIMELINE_TITLE_LIMIT,
        ) or "Court hearing"
        description_parts: list[str] = []
        if judge:
            description_parts.append(f"Before: {judge}")
        if business_text:
            description_parts.append(business_text)
        if next_hearing_date and not business_text:
            description_parts.append(f"Next: {next_hearing_date}")
        description = self._limit_text(
            " · ".join(description_parts) if description_parts else None,
            TIMELINE_DESCRIPTION_LIMIT,
        )
        context_signal = classify_timeline_context(
            title=title,
            description=description,
            has_order=False,
            has_business_text=bool(business_text),
        )
        source_ref = self._timeline_source_ref(source_family, index, event_date, title, description)
        source_raw_paths = self._timeline_raw_paths(
            rich=rich,
            compact=compact,
            data=data,
            rich_source_key=rich_source_key,
            compact_source_key=compact_source_key,
            index=index,
            compact_index=compact_index,
        )
        primary_keys = list((rich or compact or {}).keys())
        return LegalTimelineEventDraft(
            provider=self.PROVIDER,
            event_type="court_hearing",
            event_date=event_date,
            title=title,
            description=description,
            business_text=business_text,
            court_officer=judge,
            next_purpose=next_purpose or purpose,
            next_hearing_date=(next_hearing_date if next_hearing_date != event_date else None),
            source_ref=source_ref,
            source_raw_path=source_raw_paths[0] if source_raw_paths else None,
            source_raw_paths=source_raw_paths,
            source_raw_keys=primary_keys,
            source_value_excerpt=self._excerpt(business_text or description, TIMELINE_SOURCE_EXCERPT_LIMIT),
            importance=context_signal.importance,
            context_reasons=context_signal.reasons,
            confidence=0.9 if business_text else 0.7,
        )

    def _timeline_raw_paths(
        self,
        *,
        rich: dict[str, Any] | None,
        compact: dict[str, Any] | None,
        data: dict[str, Any],
        rich_source_key: str | None,
        compact_source_key: str | None,
        index: int,
        compact_index: int | None,
    ) -> list[str]:
        paths: list[str] = []
        if rich is not None and rich_source_key:
            paths.append(self._source_raw_path(self._case_data_source_ref(data, rich_source_key, index=index)))
        if compact is not None and compact_source_key:
            paths.append(
                self._source_raw_path(
                    self._case_data_source_ref(data, compact_source_key, index=compact_index or 0)
                )
            )
        return [path for path in dict.fromkeys(paths) if path]

    def _attach_orders_to_timeline(
        self,
        timeline: list[LegalTimelineEventDraft],
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalTimelineEventDraft]:
        """Attach order identities to exact-date timeline events.

        Live provider samples across High Court and district records show
        order_date matching the hearing-history date. Treat that date match as
        the stable normalized link; do not trust display URLs/blobs as identity.
        """
        order_ids_by_date: dict[str, list[str]] = {}
        for order in orders:
            order_date = (order.order_date or "").strip()
            order_id = (order.order_id or order.filename or order.source_ref or "").strip()
            if not order_date or not order_id:
                continue
            order_ids_by_date.setdefault(order_date, [])
            if order_id not in order_ids_by_date[order_date]:
                order_ids_by_date[order_date].append(order_id)

        attached_order_dates: set[str] = set()
        for event in self._events_preferred_for_order_attachment(timeline):
            event_date = event.event_date or ""
            if event_date in attached_order_dates:
                continue
            order_ids = order_ids_by_date.get(event_date, [])
            if order_ids:
                event.source_order_id = event.source_order_id or order_ids[0]
                event.source_order_ids = list(dict.fromkeys([*event.source_order_ids, *order_ids]))
                attached_order_dates.add(event_date)
        for event in timeline:
            context_signal = classify_timeline_context(
                title=event.title,
                description=event.description,
                has_order=bool(event.source_order_ids or event.source_order_id),
                has_business_text=self._has_business_text(event.description),
            )
            event.importance = context_signal.importance
            event.context_reasons = context_signal.reasons
        return timeline

    def _timeline_with_order_events(
        self,
        timeline: list[LegalTimelineEventDraft],
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalTimelineEventDraft]:
        """Attach orders to hearing rows and synthesize order-only rows.

        Some live High Court payloads return rich ``interimOrders``/
        ``judgmentOrders`` plus markdown under ``files.files`` but no hearing
        history. In the lawyer-facing timeline, those order dates are still
        legal events. We synthesize a provider-derived order row only when no
        timeline event already exists for that order date.
        """
        attached = self._attach_orders_to_timeline(timeline, orders)
        existing_dates = {event.event_date for event in attached if event.event_date}

        orders_by_date: dict[str, list[LegalCourtOrderDraft]] = {}
        for order in orders:
            order_date = (order.order_date or "").strip()
            order_id = (order.order_id or order.filename or order.source_ref or "").strip()
            if not order_date or not order_id:
                continue
            if order_date in existing_dates:
                continue
            orders_by_date.setdefault(order_date, []).append(order)

        for order_date, date_orders in sorted(orders_by_date.items()):
            event = self._order_timeline_event(order_date=order_date, orders=date_orders)
            if event:
                attached.append(event)
                existing_dates.add(order_date)

        return sorted(
            attached,
            key=lambda event: (
                event.event_date or "9999-12-31",
                event.source_ref or "",
            ),
        )

    def _order_timeline_event(
        self,
        *,
        order_date: str,
        orders: list[LegalCourtOrderDraft],
    ) -> LegalTimelineEventDraft | None:
        order_ids: list[str] = []
        labels: list[str] = []
        text_available = False
        for order in orders:
            order_id = (order.order_id or order.filename or order.source_ref or "").strip()
            if order_id and order_id not in order_ids:
                order_ids.append(order_id)
            label = self._string(order.title) or self._string(order.filename) or order_id
            if label and label not in labels:
                labels.append(label)
            text_available = text_available or bool(order.text_available or order.markdown_available)
        if not order_ids:
            return None

        title = self._order_event_title(labels=labels, order_count=len(order_ids))
        description_parts = labels[:4] or order_ids[:4]
        if len(labels) > 4 or len(order_ids) > 4:
            description_parts.append(f"+{max(len(labels), len(order_ids)) - 4} more")
        if text_available:
            description_parts.append("Provider supplied extracted order text")
        description = " · ".join(description_parts) if description_parts else None
        context_signal = classify_timeline_context(
            title=title,
            description=description,
            has_order=True,
            has_business_text=True,
        )
        return LegalTimelineEventDraft(
            provider=self.PROVIDER,
            event_type="court_order",
            event_date=order_date,
            title=title,
            description=description,
            source_ref=self._order_timeline_source_ref(order_date, order_ids),
            source_order_id=order_ids[0],
            source_order_ids=order_ids,
            source_raw_path=(
                orders[0].source_raw_path or (orders[0].source_raw_paths[0] if orders[0].source_raw_paths else None)
            ),
            source_raw_paths=list(
                dict.fromkeys(
                    path
                    for order in orders
                    for path in (order.source_raw_paths or ([order.source_raw_path] if order.source_raw_path else []))
                    if path
                )
            ),
            source_raw_keys=list(
                dict.fromkeys(key for order in orders for key in (order.source_raw_keys or []) if key)
            ),
            source_value_excerpt=description,
            importance=context_signal.importance,
            context_reasons=context_signal.reasons,
            confidence=0.85,
        )

    def _order_event_title(self, *, labels: list[str], order_count: int) -> str:
        combined = " ".join(labels).lower()
        if "final" in combined or "judgment" in combined:
            return "Final order" if order_count == 1 else "Final orders"
        if order_count > 1:
            return "Court orders"
        return "Court order"

    def _order_timeline_source_ref(self, order_date: str, order_ids: list[str]) -> str:
        digest_input = "|".join(["orders", order_date, *order_ids])
        digest = sha256(digest_input.encode("utf-8")).hexdigest()[:12]
        return f"orders:{order_date}:{digest}"

    def _events_preferred_for_order_attachment(
        self,
        timeline: list[LegalTimelineEventDraft],
    ) -> list[LegalTimelineEventDraft]:
        """Prefer the same-date row that looks like the actual hearing outcome."""
        return sorted(
            timeline,
            key=lambda event: (
                (0 if event.next_hearing_date and event.next_hearing_date != event.event_date else 1),
                0 if self._has_business_text(event.description) else 1,
                event.event_date or "",
            ),
        )

    def _has_business_text(self, description: str | None) -> bool:
        text = (description or "").strip()
        if not text:
            return False
        if text.startswith("Before:") and "·" not in text:
            return False
        if "·" in text:
            return any(part.strip() for part in text.split("·")[1:])
        return True

    def _derive_purpose_from_business(self, business_text: str) -> str | None:
        """Derive a short purpose label from the business text when no explicit purpose is available."""
        if not business_text:
            return None
        text_lower = business_text.lower()
        if "dismissed" in text_lower:
            return "Disposed"
        if "judgment" in text_lower or "decree" in text_lower:
            return "Judgment"
        if "argument" in text_lower:
            return "Arguments"
        if "hearing" in text_lower and "for hearing" in text_lower:
            return "Hearing"
        if "await lcr" in text_lower or "await record" in text_lower:
            return "Await LCR"
        if "notice" in text_lower and ("issue" in text_lower or "fresh" in text_lower):
            return "Notice"
        if "exparte" in text_lower or "ex-parte" in text_lower or "ex parte" in text_lower:
            return "Ex-parte"
        if "adjourned" in text_lower or "posted to" in text_lower:
            return "Adjourned"
        if "steps" in text_lower:
            return "For Steps"
        if "covid" in text_lower or "lockdown" in text_lower:
            return "COVID Adjournment"
        return None
