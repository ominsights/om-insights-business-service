"""Source-packet context builders for Legal intelligence brief refreshes.

This module gathers current ledger, timeline, obligation, and document context
for delta-aware refresh requests. It prepares source manifests, but it does not
build the final CE matter intelligence packet.
"""

from __future__ import annotations

from typing import Any

from services.verticals.legal.matters.source_context.collector import MatterSourceCollector
from services.verticals.legal.matters.source_context.packet_builder import MatterSourcePacketBuilder
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummarySourcePacketContextMixin(LegalMatterAISummaryHostContract):
    """Build source context and manifests used by request and worker paths."""

    def _build_matter_source_packet(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        base_summary: dict[str, Any],
    ) -> dict[str, Any]:
        packet, _full_manifest, _source_delta, _covered_manifest = self._build_matter_source_context(
            business_id=business_id,
            matter=matter,
            base_summary=base_summary,
        )
        return packet

    def _build_matter_source_context(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        base_summary: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        ledger_entries = (
            self.matter_source_ledger_repository.list_for_matter(
                business_id=business_id,
                matter_id=matter["matter_id"],
            )
            if self.matter_source_ledger_repository
            else []
        )
        timeline_events = self.timeline_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter["matter_id"],
        )
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter["matter_id"],
        )
        document_ids = list(
            dict.fromkeys(
                [
                    *MatterSourceCollector().document_ids_from_current_context(
                        matter=matter,
                        timeline_events=timeline_events,
                        obligations=obligations,
                    ),
                    *[
                        str(entry.get("source_id") or "")
                        for entry in ledger_entries
                        if entry.get("source_type") == "uploaded_document" and entry.get("source_id")
                    ],
                ]
            )
        )
        documents = self.document_repository.find_by_ids(business_id, document_ids) if document_ids else []
        builder = MatterSourcePacketBuilder(
            max_chars=getattr(self.settings, "matter_ai_summary_source_packet_max_chars", 14000),
            reference_context_builder=self._build_source_packet_reference_context,
        )
        return builder.build_with_state(
            matter=matter,
            base_summary=base_summary,
            ledger_entries=ledger_entries,
            documents=documents,
            timeline_events=timeline_events,
            obligations=obligations,
        )

    def _build_source_packet_reference_context(
        self,
        *,
        matter: dict[str, Any],
        source_delta: dict[str, Any],
    ) -> dict[str, Any]:
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if not legal_intelligence:
            return {}
        context = legal_intelligence.build_reference_context(
            matter=matter,
            normalized_payload={
                "matter": matter,
                "source_delta": source_delta,
            },
        )
        return context.model_dump(mode="json") if context else {}

    def _source_context_for_summary(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        base_summary: dict[str, Any] | None,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        if summary.get("generation_mode") != "delta_aware_refresh" or not base_summary:
            return {}, summary.get("source_manifest") or {}, {}
        packet, full_manifest, source_delta, covered_manifest = self._build_matter_source_context(
            business_id=business_id,
            matter=matter,
            base_summary=base_summary,
        )
        return (
            {
                "matter_source_packet": packet,
                "source_delta": source_delta,
                "source_delta_summary": self._source_delta_summary(source_delta),
                "source_manifest": full_manifest,
                "covered_manifest": covered_manifest,
                "trust_states": packet.get("trust_states") if isinstance(packet, dict) else {},
                "reference_context": packet.get("reference_context") if isinstance(packet, dict) else {},
            },
            full_manifest,
            covered_manifest,
        )

    def _initial_source_manifest(
        self,
        *,
        snapshot_id: str,
        source_hash: str,
        matter: dict[str, Any] | None = None,
        title: str = "Court source snapshot",
        court_source_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        note_items = []
        fingerprints = MatterSourceCollector().fingerprints
        note_source = fingerprints.note_fingerprint(matter=matter or {})
        if note_source:
            note_items.append(self._manifest_item_from_source(note_source))
        representation_source = fingerprints.representation_fingerprint(matter=matter or {})
        court_snapshot = {
            "source_id": snapshot_id,
            "source_type": "court_snapshot",
            "source_hash": source_hash,
            "change_relevant_hash": source_hash,
            "fingerprint_version": self._legal_brief_source_fingerprint_version(),
            "linked_at": None,
            "updated_at": None,
            "source_role": None,
            "title": title,
            "metadata": court_source_metadata or {},
        }
        return {
            "court_snapshot": court_snapshot,
            "representation_context": (
                [self._manifest_item_from_source(representation_source)] if representation_source else []
            ),
            "documents": [],
            "notes": note_items,
            "hearing_outcomes": [],
        }

    def _manifest_item_from_source(self, source: dict[str, Any]) -> dict[str, Any]:
        return {
            key: source.get(key)
            for key in (
                "source_id",
                "source_type",
                "source_hash",
                "change_relevant_hash",
                "content_hash",
                "context_hash",
                "processing_hash",
                "display_hash",
                "fingerprint_version",
                "linked_at",
                "updated_at",
                "source_role",
                "title",
                "metadata",
            )
        }

    def _legal_brief_source_fingerprint_version(self) -> str:
        from services.verticals.legal.matters.source_context.models import LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION

        return LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION
