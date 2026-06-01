"""Brief-source fingerprint builders for Legal Matter Intelligence.

The ledger deliberately separates display churn from evidence relevance:
`source_hash` records the whole known source state, while
`change_relevant_hash` excludes title-only and other display-only noise. When
future production data reveals false positives, add deterministic normalization
here first, then update the reinforcement playbook with the evidence.

Current document-processing limit:
v1 treats document processing enrichment as status plus chunk-count movement.
That is good enough to avoid querying chunk contents on every matter read, but
it cannot prove the extracted text is semantically identical after reprocessing.
When File Processing persists a durable content fingerprint or emits completion
events, update the document fingerprint here instead of adding UI heuristics.
"""

from __future__ import annotations

from typing import Any

from models.verticals.legal.fingerprints import stable_hash
from services.verticals.legal.matters.source_context.models import (
    LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION,
    LegalBriefSourceFingerprint,
)

COMPLETED_DOCUMENT_STATUSES = {"completed", "processed", "ready", "indexed"}
FAILED_DOCUMENT_STATUSES = {"failed", "error", "cancelled", "canceled"}
SYSTEM_GENERATED_IMPORT_NOTE = "Imported from court data. Review imported fields."
LEGACY_SYSTEM_GENERATED_IMPORT_NOTES = (
    "Imported from court data. Review all imported fields before " "relying on them.",
)


def note_content_hash(notes: str) -> str:
    """Hash matter notes while ignoring formatting and case-only edits."""

    normalized = " ".join(str(notes or "").split()).lower()
    return stable_hash({"notes_normalized": normalized})


def is_system_generated_import_note(notes: str) -> bool:
    """Return true for legacy import boilerplate that is not lawyer-authored evidence."""

    normalized = " ".join(str(notes or "").split()).lower()
    system_notes = (SYSTEM_GENERATED_IMPORT_NOTE, *LEGACY_SYSTEM_GENERATED_IMPORT_NOTES)
    return normalized in {" ".join(note.split()).lower() for note in system_notes}


def is_system_generated_import_note_source(value: Any) -> bool:
    """Return true for legacy note source rows created from import boilerplate."""

    if not isinstance(value, dict):
        return False
    metadata = value.get("metadata") if isinstance(value.get("metadata"), dict) else {}
    note_text = metadata.get("text_excerpt") or value.get("text") or value.get("notes") or ""
    return is_system_generated_import_note(str(note_text))


class LegalBriefSourceFingerprintBuilder:
    """Build canonical source fingerprints used by the Legal source ledger."""

    def representation_context_hash(self, *, matter: dict[str, Any]) -> str | None:
        """Hash the lawyer/workspace representation lens for brief meaning.

        Court facts answer who the record lists. Representation context answers
        who this workspace represents. The brief changes meaning when that lens
        changes, so source hashes must include it without duplicating opposing
        party arrays.
        """

        context = matter.get("representation_context") if isinstance(matter, dict) else None
        if not isinstance(context, dict) or not context.get("represented_parties"):
            return None
        return stable_hash(
            {
                "version": context.get("version") or "legal_representation_context_v1",
                "status": context.get("status"),
                "represented_side": context.get("represented_side"),
                "selection_mode": context.get("selection_mode"),
                "represented_parties": [
                    {
                        "party_ref": item.get("party_ref"),
                        "side": item.get("side"),
                        "ordinal": item.get("ordinal"),
                        "name": item.get("name"),
                        "serial": item.get("serial"),
                    }
                    for item in context.get("represented_parties") or []
                    if isinstance(item, dict)
                ],
            }
        )

    def representation_fingerprint(self, *, matter: dict[str, Any]) -> dict[str, Any] | None:
        context_hash = self.representation_context_hash(matter=matter)
        matter_id = str(matter.get("matter_id") or "").strip() if isinstance(matter, dict) else ""
        if not context_hash or not matter_id:
            return None
        context = matter.get("representation_context") if isinstance(matter, dict) else {}
        metadata = {
            "status": context.get("status"),
            "represented_side": context.get("represented_side"),
            "selection_mode": context.get("selection_mode"),
            "represented_party_count": len(context.get("represented_parties") or []),
        }
        return LegalBriefSourceFingerprint(
            source_type="representation_context",
            source_id=f"matter:{matter_id}:representation",
            title="Representation context",
            source_hash=context_hash,
            change_relevant_hash=context_hash,
            content_hash=context_hash,
            linked_at=context.get("confirmed_at") or matter.get("created_at"),
            updated_at=context.get("updated_at") or matter.get("updated_at"),
            metadata={key: value for key, value in metadata.items() if value not in (None, "", [], {})},
        ).model_dump(mode="json")

    def document_fingerprint(
        self,
        *,
        document: dict[str, Any],
        context: dict[str, Any],
        existing: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        document_id = str(document.get("document_id") or "").strip()
        document_metadata = document.get("metadata") if isinstance(document.get("metadata"), dict) else {}
        title = self.document_title(document, document_id)
        status = self._document_status(document)
        chunks_count = self._chunks_count(document)
        processing_state = self.processing_state(status=status, chunks_count=chunks_count)
        content_hash = self._document_content_hash(document)
        processing_hash = stable_hash(
            {
                "processing_state": processing_state,
                "chunks_count": chunks_count,
            }
        )
        role = self._primary_role(context, existing)
        context_hash = stable_hash(
            {
                "role": role,
                "roles": sorted(set(str(item) for item in context.get("roles") or [] if item)),
                "timeline_event_ids": sorted(set(str(item) for item in context.get("timeline_event_ids") or [])),
                "obligation_ids": sorted(set(str(item) for item in context.get("obligation_ids") or [])),
                "matter_linked": bool(context.get("matter_linked")),
            }
        )
        display_hash = stable_hash({"title": title})
        change_relevant_hash = stable_hash(
            {
                "fingerprint_version": LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION,
                "content_hash": content_hash,
                "context_hash": context_hash,
                "processing_hash": processing_hash,
            }
        )
        source_hash = stable_hash(
            {
                "change_relevant_hash": change_relevant_hash,
                "display_hash": display_hash,
            }
        )
        # Keep context evidence useful for QA while excluding volatile link
        # timestamps. The context_hash already captures the meaning; carrying
        # matter.updated_at here would rewrite ledger rows on unrelated edits.
        metadata_context = {
            "role": role,
            "roles": sorted(set(str(item) for item in context.get("roles") or [] if item)),
            "timeline_event_ids": sorted(set(str(item) for item in context.get("timeline_event_ids") or [])),
            "obligation_ids": sorted(set(str(item) for item in context.get("obligation_ids") or [])),
            "matter_linked": bool(context.get("matter_linked")),
        }
        metadata = {
            "status": status,
            "chunks_count": chunks_count,
            "processing_state": processing_state,
            "project_id": document.get("project_id"),
            "contexts": metadata_context,
            "content_hash_present": bool(content_hash),
            **self._document_source_metadata(document_metadata),
        }
        return LegalBriefSourceFingerprint(
            source_type="uploaded_document",
            source_id=document_id,
            source_role=role,
            title=title,
            source_hash=source_hash,
            change_relevant_hash=change_relevant_hash,
            content_hash=content_hash,
            context_hash=context_hash,
            processing_hash=processing_hash,
            display_hash=display_hash,
            linked_at=context.get("linked_at") or document.get("created_at") or (existing or {}).get("linked_at"),
            updated_at=document.get("updated_at") or (existing or {}).get("updated_at") or context.get("updated_at"),
            metadata={key: value for key, value in metadata.items() if value not in (None, "", [], {})},
        ).model_dump(mode="json")

    def _document_source_metadata(self, metadata: dict[str, Any]) -> dict[str, Any]:
        """Carry compact source-origin facts needed for Legal source trust.

        Provider auto-downloaded court orders are not lawyer uploads. The source
        delta layer needs their import snapshot identity to avoid labeling same
        import material as post-import drift, but it must not persist raw provider
        payloads or debug paths in the source ledger.
        """

        allowed_keys = (
            "document_type",
            "source",
            "source_origin",
            "legal_source_origin",
            "source_provider",
            "source_cnr_number",
            "source_snapshot_id",
            "import_snapshot_id",
            "source_material_phase",
            "source_order_id",
            "source_order_filename",
            "source_order_key",
            "order_date",
            "order_number",
            "source_ref",
        )
        return {
            key: metadata.get(key)
            for key in allowed_keys
            if metadata.get(key) not in (None, "", [], {})
        }

    def note_fingerprint(self, *, matter: dict[str, Any]) -> dict[str, Any] | None:
        notes = str(matter.get("notes") or "").strip()
        if not notes or is_system_generated_import_note(notes):
            return None
        source_id = f"matter:{matter.get('matter_id')}:notes"
        content_hash = note_content_hash(notes)
        change_relevant_hash = stable_hash(
            {
                "fingerprint_version": LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION,
                "content_hash": content_hash,
            }
        )
        return LegalBriefSourceFingerprint(
            source_type="lawyer_note",
            source_id=source_id,
            title="Matter notes",
            source_hash=change_relevant_hash,
            change_relevant_hash=change_relevant_hash,
            content_hash=content_hash,
            linked_at=matter.get("created_at"),
            updated_at=matter.get("updated_at") or matter.get("created_at"),
            metadata={"char_count": len(notes), "text_excerpt": notes[:4000]},
        ).model_dump(mode="json")

    def hearing_outcome_fingerprint(self, *, event: dict[str, Any]) -> dict[str, Any] | None:
        event_id = str(event.get("event_id") or "").strip()
        if not event_id:
            return None
        has_outcome = bool(
            event.get("hearing_note")
            or event.get("note_directions")
            or event.get("note_document_ids")
            or event.get("event_type") == "hearing_outcome"
        )
        if not has_outcome:
            return None
        source_id = f"hearing_outcome:{event_id}"
        content_hash = stable_hash(
            {
                "event_date": event.get("event_date"),
                "outcome": _clean_text(event.get("hearing_note") or event.get("description")),
                "directions": [_clean_text(item) for item in event.get("note_directions") or [] if item],
                "captured_next_date": event.get("captured_next_date") or event.get("next_date"),
                "trust_state": event.get("trust_state"),
            }
        )
        linked_docs = sorted(set(str(item) for item in event.get("note_document_ids") or [] if item))
        context_hash = stable_hash({"linked_note_document_ids": linked_docs})
        change_relevant_hash = stable_hash(
            {
                "fingerprint_version": LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION,
                "content_hash": content_hash,
                "context_hash": context_hash,
            }
        )
        return LegalBriefSourceFingerprint(
            source_type="hearing_outcome",
            source_id=source_id,
            title=event.get("title") or "Hearing outcome",
            source_hash=change_relevant_hash,
            change_relevant_hash=change_relevant_hash,
            content_hash=content_hash,
            context_hash=context_hash,
            linked_at=event.get("created_at") or event.get("event_date"),
            updated_at=event.get("note_updated_at") or event.get("updated_at") or event.get("event_date"),
            metadata={
                "event_id": event_id,
                "event_date": event.get("event_date"),
                "directions_count": len(event.get("note_directions") or []),
                "linked_document_ids": linked_docs,
                "text_excerpt": _clean_text(event.get("hearing_note") or event.get("description"))[:1000],
            },
        ).model_dump(mode="json")

    def court_snapshot_fingerprint(self, *, entry: dict[str, Any]) -> dict[str, Any]:
        metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
        source_hash = str(entry.get("source_hash") or entry.get("change_relevant_hash") or entry.get("source_id") or "")
        change_relevant_hash = str(entry.get("change_relevant_hash") or source_hash)
        return LegalBriefSourceFingerprint(
            source_type="court_snapshot",
            source_id=str(entry.get("source_id") or ""),
            source_role=entry.get("source_role"),
            title=entry.get("title") or "Court source snapshot",
            source_hash=source_hash,
            change_relevant_hash=change_relevant_hash,
            content_hash=entry.get("content_hash"),
            context_hash=entry.get("context_hash"),
            processing_hash=entry.get("processing_hash"),
            display_hash=entry.get("display_hash"),
            linked_at=entry.get("linked_at"),
            updated_at=entry.get("updated_at"),
            metadata=metadata,
        ).model_dump(mode="json")

    def document_title(self, document: dict[str, Any], document_id: str | None = None) -> str:
        return str(
            document.get("title")
            or document.get("filename")
            or document.get("original_filename")
            or document_id
            or document.get("document_id")
            or "Document"
        )

    def processing_state(self, *, status: str, chunks_count: int) -> str:
        if status in FAILED_DOCUMENT_STATUSES:
            return "failed"
        if self._is_searchable(status=status, chunks_count=chunks_count):
            return "searchable"
        if status in COMPLETED_DOCUMENT_STATUSES and chunks_count <= 0:
            return "completed_without_chunks"
        return "pending"

    def _document_content_hash(self, document: dict[str, Any]) -> str | None:
        value = (
            document.get("content_sha256")
            or document.get("content_hash")
            or document.get("sha256")
            or document.get("file_sha256")
        )
        return str(value).strip() if value else None

    def _document_status(self, document: dict[str, Any]) -> str:
        return str(document.get("status") or document.get("processing_status") or "unknown").strip().lower()

    def _chunks_count(self, document: dict[str, Any]) -> int:
        for key in ("chunks_count", "chunk_count", "searchable_chunk_count", "indexed_chunk_count"):
            try:
                return max(int(document.get(key) or 0), 0)
            except (TypeError, ValueError):
                continue
        return 0

    def _is_searchable(self, *, status: str, chunks_count: int) -> bool:
        return status in COMPLETED_DOCUMENT_STATUSES and chunks_count > 0

    def _primary_role(self, context: dict[str, Any], existing: dict[str, Any] | None) -> str:
        for candidate in (context.get("role"), (existing or {}).get("source_role"), "other"):
            value = str(candidate or "").strip()
            if value:
                return value
        return "other"


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split())
