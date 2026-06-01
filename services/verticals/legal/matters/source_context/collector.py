"""Collect active Legal matter sources for brief refresh decisions.

The collector is deliberately read-only. It gathers the current active source
state from matter links, workflow links, user hearing outcomes, and the latest
court snapshot ledger row, then fingerprinting/classification decide materiality.
"""

from __future__ import annotations

from typing import Any

from services.verticals.legal.matters.source_context.fingerprint import (
    LegalBriefSourceFingerprintBuilder,
)


class MatterSourceCollector:
    """Gather active source fingerprints grouped by source type."""

    def __init__(self, fingerprint_builder: LegalBriefSourceFingerprintBuilder | None = None):
        self.fingerprints = fingerprint_builder or LegalBriefSourceFingerprintBuilder()

    def collect(
        self,
        *,
        matter: dict[str, Any],
        ledger_entries: list[dict[str, Any]],
        documents: list[dict[str, Any]],
        timeline_events: list[dict[str, Any]] | None = None,
        obligations: list[dict[str, Any]] | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """Return current active sources; missing covered sources are diffed later."""

        timeline_events = timeline_events or []
        obligations = obligations or []
        ledger_by_key = {
            (str(entry.get("source_type") or ""), str(entry.get("source_id") or "")): dict(entry)
            for entry in ledger_entries
            if entry.get("source_type") and entry.get("source_id")
        }
        grouped: dict[str, list[dict[str, Any]]] = {
            "court_snapshot": [],
            "uploaded_document": [],
            "lawyer_note": [],
            "hearing_outcome": [],
            "representation_context": [],
        }
        court_snapshot = self._court_snapshot_source(matter=matter, ledger_entries=ledger_entries)
        if court_snapshot:
            grouped["court_snapshot"].append(court_snapshot)
        representation_source = self.fingerprints.representation_fingerprint(matter=matter)
        if representation_source:
            grouped["representation_context"].append(representation_source)

        document_contexts = self._document_contexts(
            matter=matter,
            timeline_events=timeline_events,
            obligations=obligations,
        )
        for document in documents:
            document_id = str(document.get("document_id") or "").strip()
            if not document_id or document_id not in document_contexts:
                continue
            grouped["uploaded_document"].append(
                self.fingerprints.document_fingerprint(
                    document=document,
                    context=document_contexts[document_id],
                    existing=ledger_by_key.get(("uploaded_document", document_id)),
                )
            )

        note_source = self.fingerprints.note_fingerprint(matter=matter)
        if note_source:
            grouped["lawyer_note"].append(note_source)

        for event in timeline_events:
            hearing_source = self.fingerprints.hearing_outcome_fingerprint(event=event)
            if hearing_source:
                grouped["hearing_outcome"].append(hearing_source)

        for entries in grouped.values():
            entries.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
        return grouped

    def document_ids_from_current_context(
        self,
        *,
        matter: dict[str, Any],
        timeline_events: list[dict[str, Any]] | None = None,
        obligations: list[dict[str, Any]] | None = None,
    ) -> list[str]:
        contexts = self._document_contexts(
            matter=matter,
            timeline_events=timeline_events or [],
            obligations=obligations or [],
        )
        return list(contexts)

    def _court_snapshot_source(
        self,
        *,
        matter: dict[str, Any],
        ledger_entries: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        court_entries = [entry for entry in ledger_entries if entry.get("source_type") == "court_snapshot"]
        if court_entries:
            court_entries.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
            return self.fingerprints.court_snapshot_fingerprint(entry=court_entries[0])
        if not matter.get("import_snapshot_id"):
            return None
        source_id = str(matter["import_snapshot_id"])
        return self.fingerprints.court_snapshot_fingerprint(
            entry={
                "source_type": "court_snapshot",
                "source_id": source_id,
                "source_hash": str(
                    matter.get("summary_source_hash")
                    or matter.get("last_refresh_snapshot_id")
                    or source_id
                ),
                "title": "Court source snapshot",
                "linked_at": matter.get("imported_at") or matter.get("created_at"),
                "updated_at": matter.get("last_synced_at") or matter.get("updated_at"),
                "metadata": {"provider": matter.get("import_provider")},
            }
        )

    def _document_contexts(
        self,
        *,
        matter: dict[str, Any],
        timeline_events: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
    ) -> dict[str, dict[str, Any]]:
        contexts: dict[str, dict[str, Any]] = {}
        for link in matter.get("linked_document_links") or []:
            document_id = str(link.get("document_id") or "").strip()
            if not document_id:
                continue
            context = self._ensure_document_context(contexts, document_id)
            role = str(link.get("role") or "other")
            context["matter_linked"] = True
            context["role"] = context.get("role") or role
            context["roles"].append(role)
            context["linked_at"] = context.get("linked_at") or link.get("linked_at") or matter.get("created_at")
            context["updated_at"] = context.get("updated_at") or link.get("updated_at") or matter.get("updated_at")
        if not contexts:
            for document_id in matter.get("linked_document_ids") or []:
                document_id = str(document_id or "").strip()
                if not document_id:
                    continue
                context = self._ensure_document_context(contexts, document_id)
                context["matter_linked"] = True
                context["role"] = context.get("role") or "other"
                context["roles"].append("other")
                context["linked_at"] = context.get("linked_at") or matter.get("created_at")
                context["updated_at"] = context.get("updated_at") or matter.get("updated_at")

        for event in timeline_events:
            event_id = str(event.get("event_id") or "").strip()
            for document_id in self._event_document_ids(event, keys=("linked_document_ids", "linked_document_id")):
                context = self._ensure_document_context(contexts, document_id)
                context["roles"].append("order")
                context["role"] = context.get("role") or "order"
                if event_id:
                    context["timeline_event_ids"].append(event_id)
            for document_id in self._event_document_ids(event, keys=("note_document_ids",)):
                context = self._ensure_document_context(contexts, document_id)
                context["roles"].append("note")
                context["role"] = context.get("role") or "note"
                if event_id:
                    context["timeline_event_ids"].append(event_id)

        for obligation in obligations:
            obligation_id = str(obligation.get("action_id") or obligation.get("obligation_id") or "").strip()
            for document_id in obligation.get("proof_document_ids") or []:
                document_id = str(document_id or "").strip()
                if not document_id:
                    continue
                context = self._ensure_document_context(contexts, document_id)
                context["roles"].append("evidence")
                context["role"] = context.get("role") or "evidence"
                if obligation_id:
                    context["obligation_ids"].append(obligation_id)

        for context in contexts.values():
            context["roles"] = sorted(set(context["roles"]))
            context["timeline_event_ids"] = sorted(set(context["timeline_event_ids"]))
            context["obligation_ids"] = sorted(set(context["obligation_ids"]))
        return contexts

    def _ensure_document_context(self, contexts: dict[str, dict[str, Any]], document_id: str) -> dict[str, Any]:
        if document_id not in contexts:
            contexts[document_id] = {
                "document_id": document_id,
                "role": None,
                "roles": [],
                "matter_linked": False,
                "timeline_event_ids": [],
                "obligation_ids": [],
                "linked_at": None,
                "updated_at": None,
            }
        return contexts[document_id]

    def _event_document_ids(self, event: dict[str, Any], *, keys: tuple[str, ...]) -> list[str]:
        values: list[str] = []
        for key in keys:
            value = event.get(key)
            if isinstance(value, list):
                values.extend(str(item).strip() for item in value if item)
            elif value:
                values.append(str(value).strip())
        return [value for value in dict.fromkeys(values) if value]
