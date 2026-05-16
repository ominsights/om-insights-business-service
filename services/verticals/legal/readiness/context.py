"""Legal readiness context workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.readiness.dependencies import *


class LegalReadinessContextMixin:
    """Internal workflow slice mixed into LegalReadinessService."""

    def build_matter_readiness_context(
        self,
        business_id: str,
        matter_id: str,
    ) -> MatterReadinessContext:
        """Build the bounded matter memory CE may receive for readiness augmentation."""

        matter = self._get_matter_or_raise(business_id, matter_id)
        timeline = self.timeline_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        change_signals = reviewable_change_signals_for_matter(
            matter,
            self.change_signal_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            ),
        )
        documents, document_warnings = self._document_readiness_items(
            business_id, matter
        )
        source_coverage = self._source_coverage_summary(
            timeline, obligations, documents
        )
        staleness_warnings = self._staleness_warnings(matter)
        lifecycle = build_case_lifecycle_signal(
            matter,
            timeline=timeline,
            obligations=obligations,
        )
        missing_inputs = self._missing_or_untrusted_context_items(
            matter=matter,
            obligations=obligations,
            documents=documents,
            document_warnings=document_warnings,
            staleness_warnings=staleness_warnings,
        )

        return MatterReadinessContext.model_validate(
            {
                "matter": {
                    "matter_id": matter.get("matter_id"),
                    "title": matter.get("title"),
                    "court_name": matter.get("court_name"),
                    "case_type": matter.get("case_type"),
                    "case_number": matter.get("case_number"),
                    "cnr_number": matter.get("cnr_number"),
                    "client_role": matter.get("client_role"),
                    "client_name": matter.get("client_name"),
                    "opponent_name": matter.get("opponent_name"),
                    "next_date": matter.get("next_date"),
                    "limitation_date": matter.get("limitation_date"),
                    "sync_status": matter.get("sync_status"),
                    "last_synced_at": matter.get("last_synced_at"),
                    "case_lifecycle": lifecycle.model_dump(mode="json"),
                },
                "document_ids": list(matter.get("linked_document_ids") or []),
                "timeline_highlights": self._timeline_highlights_for_context(timeline),
                "hearing_notes": [
                    self._hearing_note_readiness_item(event)
                    for event in self._recent_hearing_note_events(timeline)
                ],
                "verified_obligations": self._verified_obligations_for_context(
                    obligations
                ),
                "missing_or_untrusted_inputs": missing_inputs,
                "linked_documents": documents,
                "change_signals": self._change_signals_for_context(change_signals),
                "source_coverage": source_coverage,
                "staleness_warnings": staleness_warnings,
            }
        )

    def _timeline_highlights_for_context(
        self, timeline: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        newest_first = sorted(
            timeline,
            key=lambda event: (
                str(event.get("event_date") or ""),
                str(event.get("created_at") or ""),
            ),
            reverse=True,
        )
        highlights: list[dict[str, Any]] = []

        def event_key(event: dict[str, Any]) -> str:
            return str(event.get("event_id") or self._timeline_source_ref(event))

        seen: set[str] = set()

        def append_group(events: list[dict[str, Any]], *, group_limit: int) -> None:
            added = 0
            for event in events:
                if added >= group_limit or len(highlights) >= 5:
                    return
                key = event_key(event)
                if key in seen:
                    continue
                seen.add(key)
                added += 1
                highlights.append(self._timeline_highlight_item(event))

        with_human_context = [
            event
            for event in newest_first
            if event.get("hearing_note") or event.get("note_directions")
        ]
        critical = [
            event
            for event in newest_first
            if str(event.get("importance") or "normal") == "critical"
        ]
        important = [
            event
            for event in newest_first
            if str(event.get("importance") or "normal") == "important"
        ]
        append_group(with_human_context, group_limit=2)
        append_group(critical, group_limit=3)
        append_group(important, group_limit=3)
        append_group(newest_first, group_limit=5)
        return highlights

    def _timeline_highlight_item(self, event: dict[str, Any]) -> dict[str, Any]:
        return {
            "event_id": event.get("event_id"),
            "event_date": event.get("event_date"),
            "title": event.get("title") or event.get("event_type"),
            "description": event.get("description"),
            "business_text": event.get("business_text"),
            "court_officer": event.get("court_officer"),
            "next_purpose": event.get("next_purpose"),
            "next_hearing_date": event.get("next_hearing_date"),
            "hearing_note": event.get("hearing_note"),
            "note_directions": event.get("note_directions") or [],
            "linked_document_ids": event.get("linked_document_ids") or [],
            "importance": event.get("importance") or "normal",
            "context_reasons": event.get("context_reasons") or [],
            "source_ref": self._timeline_source_ref(event),
        }

    def _verified_obligations_for_context(
        self, obligations: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        verified = [
            obligation
            for obligation in obligations
            if obligation.get("review_status") in {"verified", "edited"}
            and obligation.get("is_active", True)
            and obligation.get("lifecycle_status", "open") in {"open", "in_progress"}
        ]
        ordered = sorted(
            verified,
            key=lambda obligation: (
                str(obligation.get("due_date") or "9999-12-31"),
                str(obligation.get("created_at") or ""),
            ),
        )
        return [
            {
                "action_id": obligation.get("action_id"),
                "description": obligation.get("description"),
                "responsible_party": obligation.get("responsible_party"),
                "due_date": obligation.get("due_date"),
                "priority": obligation.get("priority"),
                "review_status": obligation.get("review_status"),
                "lifecycle_status": obligation.get("lifecycle_status"),
                "proof_status": obligation.get("proof_status"),
                "proof_document_ids": obligation.get("proof_document_ids") or [],
                "source_ref": obligation.get("source_ref")
                or f"obligation:{obligation.get('action_id')}",
            }
            for obligation in ordered[:15]
        ]

    def _missing_or_untrusted_context_items(
        self,
        *,
        matter: dict[str, Any],
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
        document_warnings: list[str],
        staleness_warnings: list[str],
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for warning in document_warnings + staleness_warnings:
            items.append(
                {
                    "kind": "warning",
                    "message": warning,
                    "source_ref": "matter:cnr_number",
                }
            )
        for document in documents:
            if document.get("role") == "order" and not document.get("parsed_available"):
                items.append(
                    {
                        "kind": "order_pdf_not_ready",
                        "message": "Order PDF is linked but not ready for AI analysis.",
                        "document_id": document.get("document_id"),
                        "filename": document.get("filename"),
                        "source_ref": f"document:{document.get('document_id')}",
                    }
                )
        for obligation in obligations:
            if (
                obligation.get("review_status") in {"verified", "edited"}
                and obligation.get("proof_required")
                and not obligation.get("proof_document_ids")
            ):
                items.append(
                    {
                        "kind": "proof_missing",
                        "message": obligation.get("proof_required"),
                        "obligation_id": obligation.get("action_id"),
                        "source_ref": obligation.get("source_ref")
                        or f"obligation:{obligation.get('action_id')}",
                    }
                )
            if (
                obligation.get("trust_state") == "cannot_determine"
                or obligation.get("review_status") == "cannot_determine"
            ):
                items.append(
                    {
                        "kind": "cannot_determine_obligation",
                        "message": obligation.get("description"),
                        "obligation_id": obligation.get("action_id"),
                        "source_ref": obligation.get("source_ref")
                        or f"obligation:{obligation.get('action_id')}",
                    }
                )
        if matter.get("cnr_number") and not matter.get("last_synced_at"):
            items.append(
                {
                    "kind": "court_sync_missing",
                    "message": "Court data has not been refreshed after import.",
                    "source_ref": "matter:cnr_number",
                }
            )
        return self._dedupe_context_items(items)[:10]

    def _change_signals_for_context(
        self, change_signals: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        unreviewed = [
            signal
            for signal in change_signals
            if signal.get("is_new_since_last_review")
        ]
        ordered = sorted(
            unreviewed,
            key=lambda signal: str(
                signal.get("detected_at") or signal.get("created_at") or ""
            ),
            reverse=True,
        )
        return [
            {
                "change_id": signal.get("change_id"),
                "change_kind": signal.get("change_kind"),
                "title": signal.get("title"),
                "description": signal.get("description"),
                "detected_at": signal.get("detected_at"),
                "source_ref": signal.get("source_ref")
                or f"change_signal:{signal.get('change_id')}",
                "trust_state": signal.get("trust_state"),
            }
            for signal in ordered[:10]
        ]

    def _dedupe_context_items(
        self, items: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        seen: set[tuple[str, str]] = set()
        deduped: list[dict[str, Any]] = []
        for item in items:
            key = (
                str(item.get("kind") or ""),
                str(item.get("source_ref") or item.get("message") or ""),
            )
            if key in seen:
                continue
            seen.add(key)
            deduped.append(item)
        return deduped
