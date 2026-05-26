"""Build bounded Legal matter source packets for AI workflows."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Callable

from models.verticals.legal import MatterSourcePacket
from models.verticals.legal.fingerprints import stable_hash
from services.verticals.legal.matters.source_context.court_signal_summary import (
    court_signal_count,
    highest_signal_severity,
)


class MatterSourcePacketBuilder:
    """Build `MatterSourcePacket` from BS-owned matter, summary, and source state."""

    def __init__(
        self,
        *,
        max_chars: int = 14000,
        reference_context_builder: Callable[..., dict[str, Any] | None] | None = None,
    ):
        self.max_chars = max(int(max_chars or 14000), 4000)
        self.reference_context_builder = reference_context_builder

    def build(
        self,
        *,
        matter: dict[str, Any],
        base_summary: dict[str, Any],
        ledger_entries: list[dict[str, Any]],
        documents: list[dict[str, Any]],
    ) -> dict[str, Any]:
        packet, _source_manifest, _source_delta, _covered_manifest = self.build_with_state(
            matter=matter,
            base_summary=base_summary,
            ledger_entries=ledger_entries,
            documents=documents,
        )
        return packet

    def build_with_state(
        self,
        *,
        matter: dict[str, Any],
        base_summary: dict[str, Any],
        ledger_entries: list[dict[str, Any]],
        documents: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        """Build a prompt-safe packet plus full state needed for persistence.

        The CE/LLM packet is bounded for cost and latency. The returned manifest
        and delta are the full BS-owned state used for idempotency and durable
        summary versioning, so prompt trimming cannot corrupt future deltas.
        """

        current_sources = self._current_sources(matter=matter, ledger_entries=ledger_entries, documents=documents)
        source_manifest = self._source_manifest(current_sources)
        source_delta = self._source_delta(
            base_summary=base_summary,
            current_sources=current_sources,
            source_manifest=source_manifest,
        )
        reference_context = self._reference_context(matter=matter, source_delta=source_delta)
        packet = MatterSourcePacket(
            matter_id=str(matter.get("matter_id") or ""),
            core_matter_facts=self._core_matter_facts(matter),
            base_summary={
                "summary_id": base_summary.get("summary_id"),
                "completed_at": base_summary.get("completed_at"),
                "summary_sections": base_summary.get("summary_sections") or {},
                "research_results": self._compact_research_results(base_summary.get("research_results") or {}),
            },
            source_delta=source_delta,
            source_manifest=source_manifest,
            source_coverage={
                "delta_document_count": len(source_delta["documents"]),
                "delta_note_count": len(source_delta["lawyer_notes"]),
                "delta_court_snapshot_count": len(source_delta["court_snapshot_changes"]),
                "delta_court_signal_count": court_signal_count(source_delta),
                "highest_signal_severity": highest_signal_severity(source_delta),
                "removed_source_count": len(source_delta["removed_sources"]),
                "total_document_count": len(source_manifest.get("documents") or []),
                "has_notes": bool(source_manifest.get("notes")),
            },
            trust_states=self._trust_states(current_sources),
            reference_context=reference_context or {},
        ).model_dump(mode="json")
        capped_packet = self._cap_packet(packet)
        base_manifest = base_summary.get("source_manifest")
        covered_manifest = self._covered_manifest_for_packet(
            base_manifest=base_manifest if isinstance(base_manifest, dict) else {},
            full_manifest=source_manifest,
            packet=capped_packet,
        )
        return capped_packet, source_manifest, source_delta, covered_manifest

    def _reference_context(self, *, matter: dict[str, Any], source_delta: dict[str, Any]) -> dict[str, Any]:
        if not self.reference_context_builder:
            return {}
        value = self.reference_context_builder(matter=matter, source_delta=source_delta)
        return value if isinstance(value, dict) else {}

    def _current_sources(
        self,
        *,
        matter: dict[str, Any],
        ledger_entries: list[dict[str, Any]],
        documents: list[dict[str, Any]],
    ) -> dict[str, list[dict[str, Any]]]:
        by_key: dict[tuple[str, str], dict[str, Any]] = {}
        for entry in ledger_entries:
            source_type = str(entry.get("source_type") or "")
            source_id = str(entry.get("source_id") or "")
            if source_type and source_id:
                by_key[(source_type, source_id)] = dict(entry)

        has_court_snapshot_ledger = any(source_type == "court_snapshot" for source_type, _source_id in by_key)
        if matter.get("import_snapshot_id") and not has_court_snapshot_ledger:
            source_id = str(matter["import_snapshot_id"])
            by_key.setdefault(
                ("court_snapshot", source_id),
                {
                    "source_type": "court_snapshot",
                    "source_id": source_id,
                    "source_hash": str(
                        matter.get("source_normalized_hash")
                        or matter.get("last_refresh_snapshot_id")
                        or source_id
                    ),
                    "title": "Court import snapshot",
                    "linked_at": matter.get("imported_at") or matter.get("created_at"),
                    "updated_at": matter.get("last_synced_at") or matter.get("updated_at"),
                    "metadata": {"provider": matter.get("import_provider")},
                },
            )

        for document in documents:
            document_id = str(document.get("document_id") or "").strip()
            if not document_id:
                continue
            link = self._link_for_document(matter, document_id)
            existing = by_key.get(("uploaded_document", document_id), {})
            existing_metadata = existing.get("metadata") if isinstance(existing.get("metadata"), dict) else {}
            by_key[("uploaded_document", document_id)] = {
                "source_type": "uploaded_document",
                "source_id": document_id,
                "source_role": link.get("role") or existing.get("source_role"),
                "title": self._document_title(document) or existing.get("title"),
                "source_hash": self._document_hash(document, link),
                "linked_at": (
                    existing.get("linked_at")
                    or link.get("linked_at")
                    or matter.get("created_at")
                    or document.get("created_at")
                ),
                "updated_at": (
                    document.get("updated_at")
                    or existing.get("updated_at")
                    or link.get("updated_at")
                    or matter.get("updated_at")
                ),
                "metadata": {
                    **existing_metadata,
                    "status": document.get("status"),
                    "project_id": document.get("project_id") or matter.get("linked_project_id"),
                },
            }

        notes = str(matter.get("notes") or "").strip()
        if notes:
            source_id = f"matter:{matter.get('matter_id')}:notes"
            by_key.setdefault(("lawyer_note", source_id), {
                "source_type": "lawyer_note",
                "source_id": source_id,
                "title": "Matter notes",
                "source_hash": stable_hash({"notes": notes}),
                "linked_at": matter.get("created_at"),
                "updated_at": matter.get("created_at"),
                "metadata": {"char_count": len(notes), "text_excerpt": notes[:4000]},
            })

        grouped = {"court_snapshot": [], "uploaded_document": [], "lawyer_note": []}
        for (source_type, _source_id), entry in by_key.items():
            if source_type in grouped:
                grouped[source_type].append(entry)
        for entries in grouped.values():
            entries.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
        return grouped

    def _source_manifest(self, sources: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        court_snapshot = (sources.get("court_snapshot") or [None])[0]
        return {
            "schema_version": "matter_source_manifest.v1",
            "court_snapshot": self._manifest_item(court_snapshot) if court_snapshot else None,
            "documents": [self._manifest_item(item) for item in sources.get("uploaded_document") or []],
            "notes": [self._manifest_item(item) for item in sources.get("lawyer_note") or []],
        }

    def _source_delta(
        self,
        *,
        base_summary: dict[str, Any],
        current_sources: dict[str, list[dict[str, Any]]],
        source_manifest: dict[str, Any],
    ) -> dict[str, Any]:
        base_manifest_value = base_summary.get("source_manifest")
        base_manifest = base_manifest_value if isinstance(base_manifest_value, dict) else {}
        completed_at = self._parse_dt(base_summary.get("completed_at"))
        documents = [
            self._delta_document(item)
            for item in current_sources.get("uploaded_document") or []
            if self._is_delta(item, base_manifest, "documents", completed_at)
        ]
        notes = [
            self._delta_note(item)
            for item in current_sources.get("lawyer_note") or []
            if self._is_delta(item, base_manifest, "notes", completed_at)
        ]
        current_court_snapshots = (current_sources.get("court_snapshot") or [])[:1]
        court_changes = [
            self._delta_court_snapshot(item)
            for item in current_court_snapshots
            if self._is_court_delta(item, base_manifest, completed_at)
        ]
        removed_sources = self._removed_sources(base_manifest=base_manifest, source_manifest=source_manifest)
        documents.sort(key=lambda item: str(item.get("document_id") or ""))
        notes.sort(key=lambda item: str(item.get("note_id") or ""))
        court_changes.sort(key=lambda item: str(item.get("snapshot_id") or ""))
        removed_sources.sort(key=lambda item: (str(item.get("source_type") or ""), str(item.get("source_id") or "")))
        refs = []
        for item in [*documents, *notes, *court_changes, *removed_sources]:
            refs.extend(item.get("source_refs") or [])
        delta_hash = stable_hash(
            {
                "documents": documents,
                "notes": notes,
                "court_snapshot_changes": court_changes,
                "removed_sources": removed_sources,
            }
        )
        return {
            "delta_hash": delta_hash,
            "documents": documents,
            "lawyer_notes": notes,
            "court_snapshot_changes": court_changes,
            "removed_sources": removed_sources,
            "source_refs": refs,
            "source_manifest_after_delta": source_manifest,
        }

    def _removed_sources(
        self,
        *,
        base_manifest: dict[str, Any],
        source_manifest: dict[str, Any],
    ) -> list[dict[str, Any]]:
        if not isinstance(base_manifest, dict):
            return []
        removed: list[dict[str, Any]] = []
        removed.extend(
            self._removed_manifest_items(
                base_items=base_manifest.get("documents"),
                current_items=source_manifest.get("documents"),
                source_type="uploaded_document",
            )
        )
        removed.extend(
            self._removed_manifest_items(
                base_items=base_manifest.get("notes"),
                current_items=source_manifest.get("notes"),
                source_type="lawyer_note",
            )
        )
        base_court = base_manifest.get("court_snapshot")
        current_court = source_manifest.get("court_snapshot")
        if (
            isinstance(base_court, dict)
            and base_court.get("source_id")
            and (
                not isinstance(current_court, dict)
                or (
                    not self._summary_delta_ineligible(current_court)
                    and current_court.get("source_id") != base_court.get("source_id")
                    and current_court.get("source_hash") != base_court.get("source_hash")
                )
            )
        ):
            removed.append(self._removed_manifest_item(base_court, source_type="court_snapshot"))
        return removed

    def _removed_manifest_items(
        self,
        *,
        base_items: Any,
        current_items: Any,
        source_type: str,
    ) -> list[dict[str, Any]]:
        if not isinstance(base_items, list):
            return []
        current_ids = {
            str(item.get("source_id"))
            for item in current_items or []
            if isinstance(item, dict) and item.get("source_id")
        }
        return [
            self._removed_manifest_item(item, source_type=source_type)
            for item in base_items
            if isinstance(item, dict)
            and item.get("source_id")
            and str(item.get("source_id")) not in current_ids
        ]

    def _removed_manifest_item(self, item: dict[str, Any], *, source_type: str) -> dict[str, Any]:
        source_id = item.get("source_id")
        return {
            "source_type": source_type,
            "source_id": source_id,
            "title": item.get("title"),
            "source_hash": item.get("source_hash"),
            "previously_linked_at": item.get("linked_at"),
            "previously_updated_at": item.get("updated_at"),
            "reason": "source_no_longer_linked",
            "source_refs": [{"type": source_type, "source_id": source_id, "label": item.get("title")}],
        }

    def _is_delta(
        self,
        entry: dict[str, Any],
        base_manifest: dict[str, Any],
        manifest_key: str,
        completed_at: datetime | None,
    ) -> bool:
        existing = self._manifest_lookup(base_manifest.get(manifest_key), entry.get("source_id"))
        if not existing or existing.get("source_hash") != entry.get("source_hash"):
            return True
        return self._after(entry.get("linked_at"), completed_at) or self._after(entry.get("updated_at"), completed_at)

    def _is_court_delta(
        self,
        entry: dict[str, Any],
        base_manifest: dict[str, Any],
        completed_at: datetime | None,
    ) -> bool:
        existing = base_manifest.get("court_snapshot") if isinstance(base_manifest, dict) else None
        if not isinstance(existing, dict):
            return True
        if self._summary_delta_ineligible(entry):
            return False
        existing_hash = existing.get("source_hash")
        entry_hash = entry.get("source_hash")
        if existing_hash and entry_hash and existing_hash == entry_hash:
            return bool(self._court_signal_keys(entry) - set(existing.get("summary_relevant_signal_keys") or []))
        if existing.get("source_id") != entry.get("source_id"):
            return True
        if existing_hash != entry_hash:
            return True
        return self._after(entry.get("updated_at"), completed_at)

    def _court_signal_keys(self, entry: dict[str, Any]) -> set[str]:
        metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
        keys: set[str] = set()
        for signal in metadata.get("summary_relevant_signals") or []:
            if isinstance(signal, dict):
                value = signal.get("resolution_key") or signal.get("change_id")
                if value:
                    keys.add(str(value))
        return keys

    def _summary_delta_ineligible(self, entry: dict[str, Any]) -> bool:
        metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
        value = metadata.get("summary_delta_eligible", entry.get("summary_delta_eligible"))
        refresh_reason = metadata.get("refresh_reason", entry.get("refresh_reason"))
        return refresh_reason == "court_refresh" and value is False

    def _cap_packet(self, packet: dict[str, Any]) -> dict[str, Any]:
        if self._serialized_len(packet) <= self.max_chars:
            packet["truncated"] = False
            return packet
        compact = json.loads(json.dumps(packet, sort_keys=True, separators=(",", ":"), default=str))
        compact["truncated"] = True
        compact["truncation_reason"] = "matter_source_packet_max_chars"
        compact["truncated_fields"] = []
        research = compact.get("base_summary", {}).get("research_results")
        if isinstance(research, dict):
            for key in ("summary", "practical_implications", "distinguishing_factors"):
                if research.pop(key, None) is not None:
                    compact["truncated_fields"].append(f"base_summary.research_results.{key}")
            for precedent in research.get("key_precedents") or []:
                if isinstance(precedent, dict):
                    for key in ("source_excerpt", "application", "ratio"):
                        if precedent.pop(key, None) is not None:
                            compact["truncated_fields"].append(f"base_summary.research_results.key_precedents.{key}")
        delta = compact.get("source_delta") or {}
        for document in delta.get("documents") or []:
            if isinstance(document, dict) and isinstance(document.get("metadata"), dict):
                if document["metadata"].pop("raw", None) is not None:
                    compact["truncated_fields"].append("source_delta.documents.metadata.raw")
        if self._serialized_len(compact) <= self.max_chars:
            return compact
        self._compact_reference_context(compact, max_resolutions=24, max_ambiguities=16)
        if self._serialized_len(compact) <= self.max_chars:
            return compact
        self._truncate_long_strings(compact)
        if self._serialized_len(compact) > self.max_chars:
            self._truncate_long_strings(compact, max_string_chars=600)
        if self._serialized_len(compact) > self.max_chars:
            self._truncate_long_strings(compact, max_string_chars=300)
        if self._serialized_len(compact) > self.max_chars:
            self._compact_prompt_manifests(compact)
        if self._serialized_len(compact) > self.max_chars:
            self._compact_reference_context(compact, max_resolutions=12, max_ambiguities=8)
        if self._serialized_len(compact) > self.max_chars:
            self._limit_delta_lists(compact, max_documents=24, max_notes=12, max_court=4, max_removed=24)
        if self._serialized_len(compact) > self.max_chars:
            self._limit_delta_lists(compact, max_documents=12, max_notes=6, max_court=2, max_removed=12)
        if self._serialized_len(compact) > self.max_chars:
            self._limit_delta_lists(compact, max_documents=6, max_notes=3, max_court=1, max_removed=6)
        return compact

    def _compact_reference_context(
        self,
        packet: dict[str, Any],
        *,
        max_resolutions: int,
        max_ambiguities: int,
    ) -> None:
        context = packet.get("reference_context")
        if not isinstance(context, dict) or not context:
            return
        context["resolutions"] = [
            self._reference_context_prompt_item(item)
            for item in (context.get("resolutions") or [])[:max_resolutions]
            if isinstance(item, dict)
        ]
        context["ambiguities"] = [
            self._reference_context_prompt_item(item)
            for item in (context.get("ambiguities") or [])[:max_ambiguities]
            if isinstance(item, dict)
        ]
        context["guidance"] = [str(item)[:180] for item in (context.get("guidance") or [])[:2] if item]
        context.pop("source_coverage", None)
        context["truncated_for_prompt"] = True
        packet.setdefault("truncated_fields", []).append("reference_context")

    def _reference_context_prompt_item(self, item: dict[str, Any]) -> dict[str, Any]:
        return {
            key: item.get(key)
            for key in (
                "raw_text",
                "normalized_label",
                "reference_type",
                "resolution_status",
                "confidence",
                "reason",
                "safe_handling",
                "lawyer_safe_explanation",
            )
            if item.get(key) not in (None, "", [], {})
        }

    def _serialized_len(self, value: dict[str, Any]) -> int:
        return len(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str))

    def _truncate_long_strings(self, value: Any, *, max_string_chars: int = 1600) -> None:
        if isinstance(value, dict):
            for key, nested in list(value.items()):
                if isinstance(nested, str) and len(nested) > max_string_chars:
                    value[key] = nested[:max_string_chars] + "... [truncated]"
                    if isinstance(value.get("truncated_fields"), list):
                        value["truncated_fields"].append(str(key))
                else:
                    self._truncate_long_strings(nested, max_string_chars=max_string_chars)
        elif isinstance(value, list):
            for nested in value:
                self._truncate_long_strings(nested, max_string_chars=max_string_chars)

    def _compact_prompt_manifests(self, packet: dict[str, Any]) -> None:
        source_manifest = packet.get("source_manifest")
        if isinstance(source_manifest, dict):
            packet["source_manifest"] = self._manifest_prompt_summary(source_manifest)
            packet.setdefault("truncated_fields", []).append("source_manifest")
        source_delta = packet.get("source_delta")
        if isinstance(source_delta, dict) and isinstance(source_delta.get("source_manifest_after_delta"), dict):
            source_delta["source_manifest_after_delta"] = self._manifest_prompt_summary(
                source_delta["source_manifest_after_delta"]
            )
            packet.setdefault("truncated_fields", []).append("source_delta.source_manifest_after_delta")
        trust_states = packet.get("trust_states")
        if isinstance(trust_states, dict) and len(trust_states) > 40:
            keep_ids = self._delta_source_ids(packet)[:40]
            packet["trust_states"] = {
                source_id: trust_states[source_id]
                for source_id in keep_ids
                if source_id in trust_states
            }
            packet.setdefault("truncated_fields", []).append("trust_states")

    def _manifest_prompt_summary(self, manifest: dict[str, Any]) -> dict[str, Any]:
        documents = manifest.get("documents") if isinstance(manifest.get("documents"), list) else []
        notes = manifest.get("notes") if isinstance(manifest.get("notes"), list) else []
        return {
            "schema_version": manifest.get("schema_version") or "matter_source_manifest.v1",
            "court_snapshot": manifest.get("court_snapshot"),
            "document_count": len(documents),
            "note_count": len(notes),
            "document_source_ids_sample": [item.get("source_id") for item in documents[:30] if isinstance(item, dict)],
            "note_source_ids_sample": [item.get("source_id") for item in notes[:10] if isinstance(item, dict)],
            "truncated_for_prompt": True,
        }

    def _covered_manifest_for_packet(
        self,
        *,
        base_manifest: dict[str, Any],
        full_manifest: dict[str, Any],
        packet: dict[str, Any],
    ) -> dict[str, Any]:
        source_delta = packet.get("source_delta") if isinstance(packet.get("source_delta"), dict) else {}
        if not source_delta.get("truncated_for_prompt"):
            return full_manifest

        base_documents = {
            str(item.get("source_id")): dict(item)
            for item in base_manifest.get("documents") or []
            if isinstance(item, dict) and item.get("source_id")
        }
        full_documents = {
            str(item.get("source_id")): dict(item)
            for item in full_manifest.get("documents") or []
            if isinstance(item, dict) and item.get("source_id")
        }
        base_notes = {
            str(item.get("source_id")): dict(item)
            for item in base_manifest.get("notes") or []
            if isinstance(item, dict) and item.get("source_id")
        }
        full_notes = {
            str(item.get("source_id")): dict(item)
            for item in full_manifest.get("notes") or []
            if isinstance(item, dict) and item.get("source_id")
        }
        for item in source_delta.get("documents") or []:
            if isinstance(item, dict) and item.get("document_id") in full_documents:
                base_documents[str(item["document_id"])] = full_documents[str(item["document_id"])]
        for item in source_delta.get("lawyer_notes") or []:
            if isinstance(item, dict) and item.get("note_id") in full_notes:
                base_notes[str(item["note_id"])] = full_notes[str(item["note_id"])]
        court_snapshot = base_manifest.get("court_snapshot")
        full_court_snapshot = full_manifest.get("court_snapshot") or {}
        for item in source_delta.get("court_snapshot_changes") or []:
            if isinstance(item, dict) and item.get("snapshot_id") == full_court_snapshot.get("source_id"):
                court_snapshot = full_manifest.get("court_snapshot")
        for item in source_delta.get("removed_sources") or []:
            if not isinstance(item, dict):
                continue
            source_id = str(item.get("source_id") or "")
            if item.get("source_type") == "uploaded_document":
                base_documents.pop(source_id, None)
            elif item.get("source_type") == "lawyer_note":
                base_notes.pop(source_id, None)
            elif item.get("source_type") == "court_snapshot":
                court_snapshot = None

        return {
            "schema_version": "matter_source_manifest.v1",
            "court_snapshot": court_snapshot,
            "documents": sorted(base_documents.values(), key=lambda item: str(item.get("source_id") or "")),
            "notes": sorted(base_notes.values(), key=lambda item: str(item.get("source_id") or "")),
            "truncated_for_prompt": True,
            "omitted_counts": source_delta.get("omitted_counts") or {},
        }

    def _limit_delta_lists(
        self,
        packet: dict[str, Any],
        *,
        max_documents: int,
        max_notes: int,
        max_court: int,
        max_removed: int,
    ) -> None:
        source_delta = packet.get("source_delta")
        if not isinstance(source_delta, dict):
            return
        limits = {
            "documents": max_documents,
            "lawyer_notes": max_notes,
            "court_snapshot_changes": max_court,
            "removed_sources": max_removed,
        }
        omitted: dict[str, int] = {}
        for key, limit in limits.items():
            values = source_delta.get(key)
            if isinstance(values, list) and len(values) > limit:
                omitted[key] = len(values) - limit
                source_delta[key] = values[:limit]
                packet.setdefault("truncated_fields", []).append(f"source_delta.{key}")
        if omitted:
            source_delta["truncated_for_prompt"] = True
            source_delta["omitted_counts"] = omitted
            refs = []
            for item in [
                *(source_delta.get("documents") or []),
                *(source_delta.get("lawyer_notes") or []),
                *(source_delta.get("court_snapshot_changes") or []),
                *(source_delta.get("removed_sources") or []),
            ]:
                if isinstance(item, dict):
                    refs.extend(item.get("source_refs") or [])
            source_delta["source_refs"] = refs

    def _delta_source_ids(self, packet: dict[str, Any]) -> list[str]:
        source_delta = packet.get("source_delta")
        if not isinstance(source_delta, dict):
            return []
        ids: list[str] = []
        for key, id_key in (
            ("documents", "document_id"),
            ("lawyer_notes", "note_id"),
            ("court_snapshot_changes", "snapshot_id"),
            ("removed_sources", "source_id"),
        ):
            for item in source_delta.get(key) or []:
                if isinstance(item, dict) and item.get(id_key):
                    ids.append(str(item[id_key]))
        return list(dict.fromkeys(ids))

    def _manifest_item(self, entry: dict[str, Any] | None) -> dict[str, Any]:
        metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
        summary_signals = metadata.get("summary_relevant_signals")
        item = {
            "source_id": entry.get("source_id"),
            "source_hash": entry.get("source_hash"),
            "linked_at": entry.get("linked_at"),
            "updated_at": entry.get("updated_at"),
            "source_role": entry.get("source_role"),
            "title": entry.get("title"),
        }
        if isinstance(summary_signals, list):
            item["summary_relevant_signal_keys"] = [
                str(signal.get("resolution_key") or signal.get("change_id") or "")
                for signal in summary_signals
                if isinstance(signal, dict) and (signal.get("resolution_key") or signal.get("change_id"))
            ]
            item["summary_relevant_signal_count"] = len(summary_signals)
        if metadata.get("refresh_reason") == "court_refresh":
            item["refresh_reason"] = "court_refresh"
            if "summary_delta_eligible" in metadata:
                item["summary_delta_eligible"] = bool(metadata.get("summary_delta_eligible"))
        return item

    def _delta_document(self, entry: dict[str, Any]) -> dict[str, Any]:
        source_id = entry.get("source_id")
        return {
            "document_id": source_id,
            "title": entry.get("title"),
            "role": entry.get("source_role"),
            "source_hash": entry.get("source_hash"),
            "linked_at": entry.get("linked_at"),
            "updated_at": entry.get("updated_at"),
            "source_refs": [{"type": "uploaded_document", "source_id": source_id, "label": entry.get("title")}],
            "metadata": entry.get("metadata") or {},
        }

    def _delta_note(self, entry: dict[str, Any]) -> dict[str, Any]:
        source_id = entry.get("source_id")
        return {
            "note_id": source_id,
            "title": entry.get("title"),
            "source_hash": entry.get("source_hash"),
            "updated_at": entry.get("updated_at"),
            "text_excerpt": (entry.get("metadata") or {}).get("text_excerpt"),
            "source_refs": [{"type": "lawyer_note", "source_id": source_id, "label": entry.get("title")}],
            "metadata": entry.get("metadata") or {},
        }

    def _delta_court_snapshot(self, entry: dict[str, Any]) -> dict[str, Any]:
        source_id = entry.get("source_id")
        metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
        signals = [
            self._court_signal_delta(source_id, signal)
            for signal in metadata.get("summary_relevant_signals") or []
        ]
        signals = [signal for signal in signals if signal]
        source_refs = [{"type": "court_snapshot", "source_id": source_id, "label": entry.get("title")}]
        for signal in signals:
            source_refs.extend(signal.get("source_refs") or [])
        return {
            "snapshot_id": source_id,
            "title": entry.get("title"),
            "source_hash": entry.get("source_hash"),
            "updated_at": entry.get("updated_at"),
            "change_signals": signals,
            "source_refs": source_refs,
            "refresh_recommendation": metadata.get("refresh_recommendation"),
            "highest_signal_severity": metadata.get("highest_signal_severity"),
            "metadata": {
                key: value
                for key, value in metadata.items()
                if key not in {"summary_relevant_signals"}
            },
        }

    def _court_signal_delta(self, source_id: str, signal: Any) -> dict[str, Any] | None:
        if not isinstance(signal, dict):
            return None
        signal_key = signal.get("change_id") or signal.get("resolution_key")
        ref = {
            "type": "court_snapshot",
            "source_id": source_id,
            "label": signal.get("title") or signal.get("change_kind"),
        }
        if signal_key:
            ref["locator"] = f"change_signal:{signal_key}"
        return {**signal, "source_refs": [ref]}

    def _core_matter_facts(self, matter: dict[str, Any]) -> dict[str, Any]:
        fields = (
            "matter_id",
            "title",
            "cnr_number",
            "court_name",
            "court_type",
            "case_type",
            "case_number",
            "client_name",
            "client_role",
            "opponent_name",
            "petitioners",
            "respondents",
            "acts_sections",
            "next_date",
            "court_stage",
            "current_purpose",
            "linked_project_id",
        )
        return {field: matter.get(field) for field in fields if matter.get(field) not in (None, "", [], {})}

    def _compact_research_results(self, research: dict[str, Any]) -> dict[str, Any]:
        compact = {
            "authority_refs": research.get("authority_refs") or [],
            "source_quality_summary": research.get("source_quality_summary") or {},
            "key_precedents": [],
        }
        for item in (research.get("key_precedents") or [])[:8]:
            if not isinstance(item, dict):
                continue
            compact["key_precedents"].append(
                {
                    key: item.get(key)
                    for key in (
                        "title",
                        "citation",
                        "court",
                        "date",
                        "provider",
                        "document_id",
                        "url",
                        "relevance_score",
                        "precedential_weight",
                        "source_quality",
                        "support_level",
                        "verification_note",
                    )
                    if item.get(key) not in (None, "", [], {})
                }
            )
        return compact

    def _trust_states(self, sources: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        states: dict[str, Any] = {}
        for entry in sources.get("uploaded_document") or []:
            states[str(entry.get("source_id"))] = {
                "trust": "user_uploaded",
                "verified": True,
                "source_type": "uploaded_document",
                "status": (entry.get("metadata") or {}).get("status"),
            }
        for entry in sources.get("lawyer_note") or []:
            states[str(entry.get("source_id"))] = {
                "trust": "lawyer_authored",
                "verified": True,
                "source_type": "lawyer_note",
            }
        for entry in sources.get("court_snapshot") or []:
            states[str(entry.get("source_id"))] = {
                "trust": "provider_backed",
                "verified": True,
                "source_type": "court_snapshot",
            }
        return states

    def _document_hash(self, document: dict[str, Any], link: dict[str, Any]) -> str:
        return stable_hash(
            {
                "document_id": document.get("document_id"),
                "status": document.get("status"),
                "updated_at": document.get("updated_at"),
                "title": self._document_title(document),
                "role": link.get("role"),
            }
        )

    def _document_title(self, document: dict[str, Any]) -> str:
        return str(
            document.get("title")
            or document.get("filename")
            or document.get("original_filename")
            or document.get("document_id")
            or "Document"
        )

    def _link_for_document(self, matter: dict[str, Any], document_id: str) -> dict[str, Any]:
        for link in matter.get("linked_document_links") or []:
            if str(link.get("document_id") or "") == document_id:
                return link
        return {"document_id": document_id, "role": "other"}

    def _manifest_lookup(self, items: Any, source_id: str | None) -> dict[str, Any] | None:
        if not isinstance(items, list):
            return None
        return next((item for item in items if isinstance(item, dict) and item.get("source_id") == source_id), None)

    def _after(self, value: Any, boundary: datetime | None) -> bool:
        parsed = self._parse_dt(value)
        return bool(parsed and boundary and parsed > boundary)

    def _parse_dt(self, value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return self._utc_dt(value)
        if not value:
            return None
        try:
            return self._utc_dt(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
        except ValueError:
            return None

    @staticmethod
    def _utc_dt(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
