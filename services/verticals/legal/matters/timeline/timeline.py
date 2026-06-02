"""Legal matter timeline workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from models.verticals.legal import ReviewState
from services.verticals.legal.matters.support.dependencies import *


def _append_unique_strings(existing: list[str] | None, *values: str | None) -> list[str]:
    """Return a stable list of non-empty string ids without duplicates."""
    seen: set[str] = set()
    items: list[str] = []
    for value in [*(existing or []), *values]:
        item = value.strip() if isinstance(value, str) else ""
        if item and item not in seen:
            seen.add(item)
            items.append(item)
    return items


def _hearing_note_updates_for_event(
    *,
    current: dict[str, Any],
    note: str,
    directions: list[str],
    document_ids: list[str],
    updated_by: str,
) -> dict[str, Any]:
    """Build the lawyer-note and review-state updates for a timeline event."""
    prior_note_document_ids = set(_append_unique_strings(current.get("note_document_ids")))
    retained_non_note_links = [
        existing_id
        for existing_id in _append_unique_strings(
            current.get("linked_document_ids") or [current.get("linked_document_id")]
        )
        if existing_id not in prior_note_document_ids
    ]
    note_document_ids = _append_unique_strings(document_ids)
    linked_document_ids = _append_unique_strings(retained_non_note_links, *note_document_ids)
    now = datetime.now(timezone.utc)
    return {
        "hearing_note": note,
        "note_directions": directions,
        "note_document_ids": note_document_ids,
        "linked_document_id": linked_document_ids[0] if linked_document_ids else None,
        "linked_document_ids": linked_document_ids,
        "note_updated_at": now,
        "note_updated_by": updated_by,
        "review_status": "verified",
        "review_state": ReviewState.CONFIRMED.value,
        "trust_state": "user_verified",
        "updated_at": now,
    }


class LegalMatterTimelineMixin:
    """Internal workflow slice mixed into LegalMatterService."""

    def list_timeline(self, business_id: str, matter_id: str) -> list[dict[str, Any]]:
        self._ensure_matter_exists(business_id, matter_id)
        return self.timeline_repository.list_by_matter(business_id=business_id, matter_id=matter_id)

    def link_timeline_document(
        self,
        business_id: str,
        matter_id: str,
        event_id: str,
        payload: LinkLegalTimelineDocumentRequest,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        self._validate_documents_for_matter_link(business_id, [payload.document_id])
        if not self.timeline_repository.find_active_event(
            business_id=business_id,
            matter_id=matter_id,
            event_id=event_id,
        ):
            raise LegalProviderError(
                code="LEGAL_TIMELINE_EVENT_NOT_FOUND",
                message="Legal timeline event was not found",
                provider="legal",
                status_code=404,
            )
        matter = self.repository.append_document_link(
            business_id,
            matter_id,
            LegalMatterDocumentLink(
                document_id=payload.document_id,
                role=payload.role or LegalMatterDocumentRole.order,
            ),
        )
        if not matter:
            raise LegalProviderError(
                code="LEGAL_MATTER_NOT_FOUND",
                message="Legal matter not found",
                provider="legal",
                status_code=404,
            )
        self._record_matter_document_sources(business_id=business_id, matter=matter)
        event = self.timeline_repository.link_document_by_event_id(
            business_id=business_id,
            matter_id=matter_id,
            event_id=event_id,
            document_id=payload.document_id,
        )
        if not event:
            raise LegalProviderError(
                code="LEGAL_TIMELINE_EVENT_NOT_FOUND",
                message="Legal timeline event was not found",
                provider="legal",
                status_code=404,
            )
        matter = self.repository.find_by_id(business_id, matter_id)
        if matter:
            self._record_matter_document_sources(business_id=business_id, matter=matter)
        return event

    def unlink_timeline_document(
        self,
        business_id: str,
        matter_id: str,
        event_id: str,
        document_id: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        event = self.timeline_repository.unlink_document_by_event_id(
            business_id=business_id,
            matter_id=matter_id,
            event_id=event_id,
            document_id=document_id,
        )
        if not event:
            raise LegalProviderError(
                code="LEGAL_TIMELINE_EVENT_NOT_FOUND",
                message="Legal timeline event was not found",
                provider="legal",
                status_code=404,
            )
        matter = self.repository.find_by_id(business_id, matter_id)
        if matter:
            self._record_matter_document_sources(business_id=business_id, matter=matter)
        return event

    def log_hearing_outcome(
        self,
        business_id: str,
        matter_id: str,
        payload: LogLegalHearingOutcomeRequest,
        *,
        created_by: str,
    ) -> LegalHearingOutcomeResponse:
        self._ensure_matter_editable(business_id, matter_id)
        matter = self._get_matter_or_raise(business_id, matter_id)
        if payload.document_ids:
            self._validate_documents_for_matter_link(business_id, payload.document_ids)
            for document_id in payload.document_ids:
                self.repository.append_document_link(
                    business_id,
                    matter_id,
                    LegalMatterDocumentLink(
                        document_id=document_id,
                        role=LegalMatterDocumentRole.note,
                    ),
                )

        source_ref = (
            f"post_hearing:{payload.client_request_id}"
            if payload.client_request_id
            else f"post_hearing:{datetime.now(timezone.utc).isoformat()}"
        )
        if payload.event_id:
            current_event = self.timeline_repository.find_active_event(
                business_id=business_id,
                matter_id=matter_id,
                event_id=payload.event_id,
            )
            if not current_event:
                raise LegalProviderError(
                    code="LEGAL_TIMELINE_EVENT_NOT_FOUND",
                    message="Legal timeline event was not found",
                    provider="legal",
                    status_code=404,
                )
            event = self.timeline_repository.update_event_note_fields(
                business_id=business_id,
                matter_id=matter_id,
                event_id=payload.event_id,
                updates=_hearing_note_updates_for_event(
                    current=current_event,
                    note=payload.outcome,
                    directions=payload.directions,
                    document_ids=payload.document_ids,
                    updated_by=created_by,
                ),
            )
            if not event:
                raise LegalProviderError(
                    code="LEGAL_TIMELINE_EVENT_NOT_FOUND",
                    message="Legal timeline event was not found",
                    provider="legal",
                    status_code=404,
                )
            source_ref = event.get("source_ref") or source_ref
        else:
            current_event = (
                self.timeline_repository.find_active_event_by_source_ref(
                    business_id=business_id,
                    matter_id=matter_id,
                    source_ref=source_ref,
                )
                if payload.client_request_id
                else None
            )
            if current_event:
                event = self.timeline_repository.update_event_note_fields(
                    business_id=business_id,
                    matter_id=matter_id,
                    event_id=current_event["event_id"],
                    updates=_hearing_note_updates_for_event(
                        current=current_event,
                        note=payload.outcome,
                        directions=payload.directions,
                        document_ids=payload.document_ids,
                        updated_by=created_by,
                    ),
                ) or current_event
            else:
                event = self.timeline_repository.create_one(
                    business_id=business_id,
                    matter_id=matter_id,
                    snapshot_id=None,
                    event={
                        "event_type": "hearing_outcome",
                        "event_date": payload.hearing_date.isoformat(),
                        "title": "Hearing outcome",
                        "description": payload.outcome,
                        "source_type": "lawyer_note",
                        "source_ref": source_ref,
                        "linked_document_id": (payload.document_ids[0] if payload.document_ids else None),
                        "linked_document_ids": payload.document_ids,
                        "hearing_note": payload.outcome,
                        "note_document_ids": payload.document_ids,
                        "note_directions": payload.directions,
                        "note_updated_at": datetime.now(timezone.utc),
                        "note_updated_by": created_by,
                        "confidence": 1.0,
                        "review_status": "verified",
                        "trust_state": "user_verified",
                        "created_by": created_by,
                    },
                )
        direction_actions = [
            {
                "action_type": "post_hearing_direction",
                "description": direction,
                "responsible_party": None,
                "owner_user_id": None,
                "due_date": (payload.next_date.isoformat() if payload.next_date else None),
                "priority": "normal",
                "status": "needs_review",
                "source_event_id": event.get("event_id"),
                "source_order_id": None,
                "source_document_id": (payload.document_ids[0] if payload.document_ids else None),
                "source_ref": source_ref,
                "proof_required": "Link proof or filing document when available",
                "proof_document_ids": payload.document_ids,
                "confidence": 1.0,
                "review_status": "unreviewed",
                "trust_state": "user_verified",
                "client_safe_summary": None,
                "review_metadata": {"created_from": "post_hearing_quick_capture"},
            }
            for direction in payload.directions
        ]
        obligation_candidates = self.action_repository.replace_post_hearing_directions(
            business_id=business_id,
            matter_id=matter_id,
            source_event_id=event["event_id"],
            snapshot_id=None,
            actions=direction_actions,
        )
        if self._should_update_next_date_from_hearing_note(matter, payload):
            matter = (
                self.repository.update_next_date_from_hearing_note(
                    business_id,
                    matter_id,
                    next_date=payload.next_date.isoformat(),
                )
                or matter
            )
        refreshed_matter = self.repository.find_by_id(business_id, matter_id) or matter
        self._record_hearing_outcome_source(business_id=business_id, matter=refreshed_matter)
        matter = self._enrich_matter_for_detail(
            business_id,
            matter_id,
            include_matter_graph=True,
        ) or matter
        return LegalHearingOutcomeResponse(
            matter=matter,
            timeline_event=event,
            obligation_candidates=obligation_candidates,
        )

    def _should_update_next_date_from_hearing_note(
        self,
        matter: dict[str, Any],
        payload: LogLegalHearingOutcomeRequest,
    ) -> bool:
        """Prevent old hearing annotations from regressing the current next date."""
        if not payload.next_date:
            return False
        current_next_date = self._parse_date(matter.get("next_date"))
        if not current_next_date:
            return True
        hearing_date = payload.hearing_date
        if current_next_date == hearing_date:
            return True
        return payload.next_date >= current_next_date

    def _parse_date(self, value: Any) -> date | None:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if not value:
            return None
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None

    def _parse_datetime(self, value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        if isinstance(value, date):
            return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

    def _dump_value(self, value: Any) -> Any:
        if hasattr(value, "model_dump"):
            return value.model_dump(mode="json")
        if isinstance(value, list):
            return [self._dump_value(item) for item in value]
        if isinstance(value, dict):
            return {key: self._dump_value(item) for key, item in value.items()}
        return value

    def _dump_model(self, value: Any) -> Any:
        return self._dump_value(value)

    def _snapshot_value(self, snapshot: Any, field: str) -> Any:
        if isinstance(snapshot, dict):
            return snapshot.get(field)
        return getattr(snapshot, field, None)

    def _clip(self, value: str, limit: int) -> str:
        return value[:limit].strip() or value[:limit]
