"""Build source-backed matter obligation packets for CE/MCP."""

from __future__ import annotations

from typing import Any

from models.verticals.legal.fingerprints import stable_hash
from services.verticals.legal.matters.source_context.collector import MatterSourceCollector
from services.verticals.legal.matters.source_context.packet_builder import MatterSourcePacketBuilder

VOLATILE_PACKET_HASH_FIELDS = {
    "linked_at",
    "updated_at",
    "previously_linked_at",
    "previously_updated_at",
    "context_id",
}


class LegalMatterObligationPacketBuilder:
    """Build the bounded packet used by the matter-level obligation review."""

    def __init__(self, *, max_chars: int = 50000, reference_context_builder=None):
        self.max_chars = max(int(max_chars or 50000), 8000)
        self.reference_context_builder = reference_context_builder

    def build(
        self,
        *,
        matter: dict[str, Any],
        ledger_entries: list[dict[str, Any]],
        documents: list[dict[str, Any]],
        timeline_events: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
        latest_summary: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        source_packet, manifest, source_delta, covered_manifest = MatterSourcePacketBuilder(
            max_chars=self.max_chars,
            reference_context_builder=self.reference_context_builder,
        ).build_with_state(
            matter=matter,
            base_summary=latest_summary or {},
            ledger_entries=ledger_entries,
            documents=documents,
            timeline_events=timeline_events,
            obligations=obligations,
        )
        allowed_refs = self._allowed_source_refs(manifest)
        packet = {
            "schema_version": "legal_matter_obligation_packet_v1",
            "matter_id": matter.get("matter_id"),
            "matter": source_packet.get("core_matter_facts") or {},
            "representation_context": matter.get("representation_context") or {},
            "source_context": source_packet,
            "source_manifest": manifest,
            "source_delta": source_delta,
            "source_coverage": {
                **(source_packet.get("source_coverage") or {}),
                "allowed_source_ref_count": len(allowed_refs),
                "document_count": len(documents),
                "timeline_event_count": len(timeline_events),
                "existing_obligation_count": len(obligations),
            },
            "allowed_source_refs": allowed_refs,
            "documents": self._compact_documents(documents),
            "timeline_highlights": self._compact_timeline(timeline_events),
            "existing_obligations": self._compact_obligations(obligations),
            "previous_brief_orientation": self._brief_orientation(latest_summary),
            "rules": {
                "external_research": "not_allowed",
                "brief_is_evidence": False,
                "require_original_source_refs": True,
                "lawyer_review_required_before_readiness": True,
            },
        }
        packet["source_manifest_hash"] = stable_hash(self._stable_hash_payload(manifest))
        packet["packet_hash"] = stable_hash(self._stable_hash_payload(packet))
        return packet, manifest, source_delta, covered_manifest

    def _stable_hash_payload(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: self._stable_hash_payload(item)
                for key, item in value.items()
                if key not in VOLATILE_PACKET_HASH_FIELDS
            }
        if isinstance(value, list):
            return [self._stable_hash_payload(item) for item in value]
        return value

    def _allowed_source_refs(self, manifest: dict[str, Any]) -> list[dict[str, Any]]:
        refs: list[dict[str, Any]] = []
        court = manifest.get("court_snapshot")
        if isinstance(court, dict) and court.get("source_id"):
            refs.append(self._ref("court_snapshot", court))
        for source_type, key in (
            ("representation_context", "representation_context"),
            ("uploaded_document", "documents"),
            ("lawyer_note", "notes"),
            ("hearing_outcome", "hearing_outcomes"),
        ):
            for item in manifest.get(key) or []:
                if isinstance(item, dict) and item.get("source_id"):
                    refs.append(self._ref(source_type, item))
        return refs

    def _ref(self, source_type: str, item: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": source_type,
            "source_id": str(item.get("source_id") or ""),
            "label": item.get("title") or item.get("source_role") or source_type.replace("_", " ").title(),
        }

    def _compact_documents(self, documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "document_id": doc.get("document_id") or doc.get("id"),
                "title": doc.get("filename") or doc.get("title") or doc.get("original_filename"),
                "status": doc.get("status"),
                "processing_status": doc.get("processing_status"),
                "role": doc.get("role"),
            }
            for doc in documents[:80]
        ]

    def _compact_timeline(self, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        compact = sorted(
            events,
            key=lambda item: str(item.get("event_date") or item.get("created_at") or ""),
            reverse=True,
        )
        return [
            {
                "event_id": event.get("event_id"),
                "event_date": event.get("event_date"),
                "event_type": event.get("event_type"),
                "title": event.get("title"),
                "description": str(event.get("description") or event.get("notes") or "")[:500],
                "linked_document_ids": event.get("linked_document_ids") or [],
            }
            for event in compact[:40]
        ]

    def _compact_obligations(self, obligations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "action_id": item.get("action_id"),
                "description": str(item.get("description") or "")[:400],
                "lawyer_action": item.get("lawyer_action"),
                "review_status": item.get("review_status"),
                "lifecycle_status": item.get("lifecycle_status"),
                "responsible_party": item.get("responsible_party"),
                "due_date": item.get("due_date"),
                "source_refs": item.get("source_refs")
                or ([item.get("source_ref")] if item.get("source_ref") else []),
            }
            for item in obligations[:120]
        ]

    def _brief_orientation(self, latest_summary: dict[str, Any] | None) -> dict[str, Any]:
        if not latest_summary:
            return {"available": False, "orientation_only": True}
        sections = latest_summary.get("summary_sections") or {}
        return {
            "available": True,
            "orientation_only": True,
            "summary_id": latest_summary.get("summary_id"),
            "headline": latest_summary.get("headline"),
            "current_status": sections.get("current_status"),
            "one_line_takeaway": sections.get("one_line_takeaway"),
        }


def document_ids_for_obligation_sources(
    *,
    matter: dict[str, Any],
    timeline_events: list[dict[str, Any]],
    obligations: list[dict[str, Any]],
) -> list[str]:
    """Return matter-linked document IDs that CE may use for evidence retrieval."""

    return MatterSourceCollector().document_ids_from_current_context(
        matter=matter,
        timeline_events=timeline_events,
        obligations=obligations,
    )
