"""Source-ledger recording and reconciliation for Legal matter actions.

This mixin is the write-side companion to `matters.source_context`. Any user
action that changes evidence available to the Matter Intelligence brief should
flow through here, not through one-off hashes in timeline, obligation, or list
code. Court snapshot ledger writes remain owned by the provider refresh path.

Scale note:
the v1 implementation re-collects all active source context on each relevant
matter action. That keeps correctness simple for small matters. If real usage
shows large matters or bulk linking make this expensive, add scoped collectors
or an authenticated File Processing completion event into this boundary. Do not
add background threads or let File Processing mutate Legal ledger collections.
"""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.source_context.collector import MatterSourceCollector
from services.verticals.legal.matters.source_context.delta_classifier import MatterSourceDeltaClassifier
from services.verticals.legal.matters.source_context.models import (
    REFRESH_RELEVANT_CHANGE_CLASSES,
)
from services.verticals.legal.matters.source_context.packet_builder import MatterSourcePacketBuilder
from services.verticals.legal.matters.support.dependencies import *


class LegalMatterSourceRecordingMixin:
    """Own source-ledger writes for lawyer-owned and document-owned sources."""

    def _record_current_matter_sources(self, *, business_id: str, matter: dict[str, Any]) -> None:
        if not self.matter_source_ledger_repository:
            return
        timeline_events = self.timeline_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter["matter_id"],
        )
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter["matter_id"],
        )
        collector = MatterSourceCollector()
        document_ids = collector.document_ids_from_current_context(
            matter=matter,
            timeline_events=timeline_events,
            obligations=obligations,
        )
        documents = self.document_repository.find_by_ids(business_id, document_ids) if document_ids else []
        ledger_entries = self.matter_source_ledger_repository.list_for_matter(
            business_id=business_id,
            matter_id=matter["matter_id"],
        )
        sources = collector.collect(
            matter=matter,
            ledger_entries=ledger_entries,
            documents=documents,
            timeline_events=timeline_events,
            obligations=obligations,
        )
        active_ids_by_type = {
            "uploaded_document": self._upsert_source_group(
                business_id=business_id,
                matter_id=matter["matter_id"],
                sources=sources.get("uploaded_document") or [],
            ),
            "lawyer_note": self._upsert_source_group(
                business_id=business_id,
                matter_id=matter["matter_id"],
                sources=sources.get("lawyer_note") or [],
            ),
            "hearing_outcome": self._upsert_source_group(
                business_id=business_id,
                matter_id=matter["matter_id"],
                sources=sources.get("hearing_outcome") or [],
            ),
        }
        for source_type, active_ids in active_ids_by_type.items():
            if hasattr(self.matter_source_ledger_repository, "mark_missing_sources_deleted"):
                self.matter_source_ledger_repository.mark_missing_sources_deleted(
                    business_id=business_id,
                    matter_id=matter["matter_id"],
                    source_type=source_type,
                    active_source_ids=active_ids,
                )
        self._refresh_brief_source_delta_counter(
            business_id=business_id,
            matter=matter,
            current_sources=sources,
        )

    def _record_matter_document_sources(self, *, business_id: str, matter: dict[str, Any]) -> None:
        self._record_current_matter_sources(business_id=business_id, matter=matter)

    def _record_matter_note_source(self, *, business_id: str, matter: dict[str, Any]) -> None:
        self._record_current_matter_sources(business_id=business_id, matter=matter)

    def _record_hearing_outcome_source(self, *, business_id: str, matter: dict[str, Any]) -> None:
        self._record_current_matter_sources(business_id=business_id, matter=matter)

    def _reconcile_matter_sources(self, *, business_id: str, matter: dict[str, Any]) -> None:
        """Re-fingerprint active sources when lazy state like doc processing changed."""

        self._record_current_matter_sources(business_id=business_id, matter=matter)

    def _upsert_source_group(
        self,
        *,
        business_id: str,
        matter_id: str,
        sources: list[dict[str, Any]],
    ) -> list[str]:
        active_ids: list[str] = []
        for source in sources:
            source_id = str(source.get("source_id") or "").strip()
            source_type = str(source.get("source_type") or "").strip()
            source_hash = str(source.get("source_hash") or "").strip()
            if not source_id or not source_type or not source_hash:
                continue
            active_ids.append(source_id)
            self.matter_source_ledger_repository.upsert_entry(
                business_id=business_id,
                matter_id=matter_id,
                source_type=source_type,
                source_id=source_id,
                source_role=source.get("source_role"),
                title=source.get("title"),
                source_hash=source_hash,
                change_relevant_hash=source.get("change_relevant_hash"),
                content_hash=source.get("content_hash"),
                context_hash=source.get("context_hash"),
                processing_hash=source.get("processing_hash"),
                display_hash=source.get("display_hash"),
                fingerprint_version=source.get("fingerprint_version"),
                linked_at=source.get("linked_at"),
                updated_at=source.get("updated_at"),
                metadata=source.get("metadata") or {},
            )
        return active_ids

    def _active_document_source_links(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
    ) -> list[LegalMatterDocumentLink]:
        matter_links = [
            LegalMatterDocumentLink(
                document_id=str(link.get("document_id") or ""),
                role=link.get("role") or LegalMatterDocumentRole.other,
            )
            for link in matter.get("linked_document_links") or []
            if link.get("document_id")
        ]
        if not matter_links:
            matter_links = self._document_links_for_requested_ids(matter, matter.get("linked_document_ids") or [])
        workflow_links = self._workflow_document_links(
            business_id=business_id,
            matter_id=str(matter.get("matter_id") or ""),
        )
        return self._merge_document_links(matter_links, workflow_links)

    def _workflow_document_links(self, *, business_id: str, matter_id: str) -> list[LegalMatterDocumentLink]:
        if not matter_id:
            return []
        links: list[LegalMatterDocumentLink] = []
        for event in self.timeline_repository.list_by_matter(business_id=business_id, matter_id=matter_id):
            for document_id in event.get("linked_document_ids") or [event.get("linked_document_id")]:
                if document_id:
                    links.append(
                        LegalMatterDocumentLink(
                            document_id=str(document_id),
                            role=LegalMatterDocumentRole.order,
                        )
                    )
            for document_id in event.get("note_document_ids") or []:
                if document_id:
                    links.append(
                        LegalMatterDocumentLink(
                            document_id=str(document_id),
                            role=LegalMatterDocumentRole.note,
                        )
                    )
        for obligation in self.action_repository.list_by_matter(business_id=business_id, matter_id=matter_id):
            for document_id in obligation.get("proof_document_ids") or []:
                if document_id:
                    links.append(
                        LegalMatterDocumentLink(
                            document_id=str(document_id),
                            role=LegalMatterDocumentRole.evidence,
                        )
                    )
        return links

    @staticmethod
    def _merge_document_links(
        primary_links: list[LegalMatterDocumentLink],
        protected_links: list[LegalMatterDocumentLink],
    ) -> list[LegalMatterDocumentLink]:
        merged: dict[str, LegalMatterDocumentLink] = {}
        for link in [*primary_links, *protected_links]:
            document_id = str(link.document_id or "").strip()
            if not document_id or document_id in merged:
                continue
            merged[document_id] = LegalMatterDocumentLink(document_id=document_id, role=link.role)
        return list(merged.values())

    @staticmethod
    def _document_links_for_requested_ids(
        current_matter: dict[str, Any],
        document_ids: list[str],
    ) -> list[LegalMatterDocumentLink]:
        current_roles = {
            str(link.get("document_id") or ""): link.get("role") or LegalMatterDocumentRole.other
            for link in current_matter.get("linked_document_links") or []
            if link.get("document_id")
        }
        return [
            LegalMatterDocumentLink(
                document_id=str(document_id),
                role=current_roles.get(str(document_id), LegalMatterDocumentRole.other),
            )
            for document_id in document_ids
            if document_id
        ]

    def _refresh_brief_source_delta_counter(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        current_sources: dict[str, list[dict[str, Any]]] | None = None,
    ) -> None:
        if not self.matter_ai_summary_repository:
            return
        latest = self.matter_ai_summary_repository.find_latest_completed(
            business_id=business_id,
            matter_id=matter["matter_id"],
        )
        if not latest:
            return
        if current_sources is None:
            packet = self._build_matter_source_packet(business_id=business_id, matter=matter, base_summary=latest)
            source_delta = packet.get("source_delta") or {}
        else:
            source_manifest = MatterSourcePacketBuilder().source_manifest_for_sources(current_sources)
            source_delta = MatterSourceDeltaClassifier().classify(
                base_summary=latest,
                current_sources=current_sources,
                source_manifest=source_manifest,
            )
        self.repository.mark_brief_source_delta(
            business_id,
            matter["matter_id"],
            pending_count=self._reviewable_source_delta_count(source_delta),
            status=self._brief_source_status(source_delta),
        )

    def _brief_source_status(self, source_delta: dict[str, Any]) -> str:
        if self._court_signal_count_for_source_delta(source_delta):
            return "refresh_required"
        if self._source_delta_has_change_class(source_delta, "initial_import_material_ready"):
            return "initial_import_material_ready"
        if self._reviewable_source_delta_count(source_delta) > 0:
            return "refresh_available"
        if self._source_delta_has_change_class(source_delta, "initial_import_settling"):
            return "initial_import_settling"
        if self._source_delta_has_change_class(source_delta, "evidence_pending"):
            return "evidence_pending"
        return "clean"

    def _reviewable_source_delta_count(self, source_delta: dict[str, Any]) -> int:
        count = 0
        for item in self._flat_source_delta_items(source_delta, include_court=False):
            if item.get("change_class") in REFRESH_RELEVANT_CHANGE_CLASSES:
                count += 1
        court_signal_count = int(self._court_signal_count_for_source_delta(source_delta) or 0)
        if court_signal_count:
            return count + court_signal_count
        return count + sum(
            1
            for item in source_delta.get("court_snapshot_changes") or []
            if isinstance(item, dict) and item.get("change_class") in REFRESH_RELEVANT_CHANGE_CLASSES
        )

    def _source_delta_count(self, source_delta: dict[str, Any]) -> int:
        return self._source_record_count(source_delta)

    def _source_record_count(self, source_delta: dict[str, Any]) -> int:
        return sum(
            len(source_delta.get(key) or [])
            for key in (
                "documents",
                "lawyer_notes",
                "hearing_outcomes",
                "representation_context",
                "court_snapshot_changes",
                "removed_sources",
            )
        )

    def _source_delta_types(self, source_delta: dict[str, Any]) -> list[str]:
        types = []
        if source_delta.get("documents"):
            types.append("uploaded_document")
        if source_delta.get("lawyer_notes"):
            types.append("lawyer_note")
        if source_delta.get("hearing_outcomes"):
            types.append("hearing_outcome")
        if source_delta.get("representation_context"):
            types.append("representation_context")
        if source_delta.get("court_snapshot_changes"):
            types.append("court_snapshot")
        if source_delta.get("removed_sources"):
            types.append("removed_source")
        if source_delta.get("quiet_changes"):
            types.append("quiet_metadata_changed")
        return types

    def _flat_source_delta_items(
        self,
        source_delta: dict[str, Any],
        *,
        include_court: bool = True,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        keys = ["documents", "lawyer_notes", "hearing_outcomes", "representation_context", "removed_sources"]
        if include_court:
            keys.append("court_snapshot_changes")
        for key in keys:
            items.extend([item for item in source_delta.get(key) or [] if isinstance(item, dict)])
        return items

    def _source_delta_has_change_class(self, source_delta: dict[str, Any], change_class: str) -> bool:
        return any(item.get("change_class") == change_class for item in self._flat_source_delta_items(source_delta))

    def _court_signal_count_for_source_delta(self, source_delta: dict[str, Any]) -> int:
        from services.verticals.legal.matters.source_context.court_signal_summary import court_signal_count

        return court_signal_count(source_delta)
