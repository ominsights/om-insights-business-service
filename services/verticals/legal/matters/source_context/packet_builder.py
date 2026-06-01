"""Build bounded Legal matter source packets for AI workflows."""

from __future__ import annotations

import json
from typing import Any, Callable

from models.verticals.legal import MatterSourcePacket
from services.verticals.legal.matters.source_context.collector import MatterSourceCollector
from services.verticals.legal.matters.source_context.court_signal_summary import (
    court_signal_count,
    highest_signal_severity,
)
from services.verticals.legal.matters.source_context.delta_classifier import (
    MatterSourceDeltaClassifier,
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
        timeline_events: list[dict[str, Any]] | None = None,
        obligations: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        packet, _source_manifest, _source_delta, _covered_manifest = self.build_with_state(
            matter=matter,
            base_summary=base_summary,
            ledger_entries=ledger_entries,
            documents=documents,
            timeline_events=timeline_events,
            obligations=obligations,
        )
        return packet

    def build_with_state(
        self,
        *,
        matter: dict[str, Any],
        base_summary: dict[str, Any],
        ledger_entries: list[dict[str, Any]],
        documents: list[dict[str, Any]],
        timeline_events: list[dict[str, Any]] | None = None,
        obligations: list[dict[str, Any]] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        """Build a prompt-safe packet plus full state needed for persistence.

        The CE/LLM packet is bounded for cost and latency. The returned manifest
        and delta are the full BS-owned state used for idempotency and durable
        summary versioning, so prompt trimming cannot corrupt future deltas.
        """

        collector = MatterSourceCollector()
        current_sources = collector.collect(
            matter=matter,
            ledger_entries=ledger_entries,
            documents=documents,
            timeline_events=timeline_events or [],
            obligations=obligations or [],
        )
        source_manifest = self._source_manifest(current_sources)
        source_delta = MatterSourceDeltaClassifier().classify(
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
                "delta_hearing_outcome_count": len(source_delta.get("hearing_outcomes") or []),
                "delta_representation_context_count": len(source_delta.get("representation_context") or []),
                "delta_court_snapshot_count": len(source_delta["court_snapshot_changes"]),
                "delta_court_signal_count": court_signal_count(source_delta),
                "highest_signal_severity": highest_signal_severity(source_delta),
                "removed_source_count": len(source_delta["removed_sources"]),
                "total_document_count": len(source_manifest.get("documents") or []),
                "has_notes": bool(source_manifest.get("notes")),
                "source_delta_summary": source_delta.get("source_delta_summary") or {},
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

    def source_manifest_for_sources(self, sources: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        """Build the durable manifest for sources that were already collected.

        Source-recording paths already have current fingerprints in memory after
        reconciling the ledger. Reusing this helper keeps the manifest shape
        centralized without forcing another timeline, obligation, document, and
        ledger collection just to refresh the brief-source counter.
        """

        return self._source_manifest(sources)

    def _reference_context(self, *, matter: dict[str, Any], source_delta: dict[str, Any]) -> dict[str, Any]:
        if not self.reference_context_builder:
            return {}
        value = self.reference_context_builder(matter=matter, source_delta=source_delta)
        return value if isinstance(value, dict) else {}

    def _source_manifest(self, sources: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        court_snapshot = (sources.get("court_snapshot") or [None])[0]
        return {
            "court_snapshot": self._manifest_item(court_snapshot) if court_snapshot else None,
            "representation_context": [
                self._manifest_item(item) for item in sources.get("representation_context") or []
            ],
            "documents": [self._manifest_item(item) for item in sources.get("uploaded_document") or []],
            "notes": [self._manifest_item(item) for item in sources.get("lawyer_note") or []],
            "hearing_outcomes": [
                self._manifest_item(item) for item in sources.get("hearing_outcome") or []
            ],
        }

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
        hearing_outcomes = (
            manifest.get("hearing_outcomes") if isinstance(manifest.get("hearing_outcomes"), list) else []
        )
        representation_context = (
            manifest.get("representation_context")
            if isinstance(manifest.get("representation_context"), list)
            else []
        )
        return {
            "court_snapshot": manifest.get("court_snapshot"),
            "representation_context_count": len(representation_context),
            "document_count": len(documents),
            "note_count": len(notes),
            "hearing_outcome_count": len(hearing_outcomes),
            "representation_source_ids_sample": [
                item.get("source_id") for item in representation_context[:5] if isinstance(item, dict)
            ],
            "document_source_ids_sample": [item.get("source_id") for item in documents[:30] if isinstance(item, dict)],
            "note_source_ids_sample": [item.get("source_id") for item in notes[:10] if isinstance(item, dict)],
            "hearing_outcome_source_ids_sample": [
                item.get("source_id") for item in hearing_outcomes[:10] if isinstance(item, dict)
            ],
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
        base_hearing_outcomes = {
            str(item.get("source_id")): dict(item)
            for item in base_manifest.get("hearing_outcomes") or []
            if isinstance(item, dict) and item.get("source_id")
        }
        full_hearing_outcomes = {
            str(item.get("source_id")): dict(item)
            for item in full_manifest.get("hearing_outcomes") or []
            if isinstance(item, dict) and item.get("source_id")
        }
        base_representation_context = {
            str(item.get("source_id")): dict(item)
            for item in base_manifest.get("representation_context") or []
            if isinstance(item, dict) and item.get("source_id")
        }
        full_representation_context = {
            str(item.get("source_id")): dict(item)
            for item in full_manifest.get("representation_context") or []
            if isinstance(item, dict) and item.get("source_id")
        }
        for item in source_delta.get("documents") or []:
            if isinstance(item, dict) and item.get("document_id") in full_documents:
                base_documents[str(item["document_id"])] = full_documents[str(item["document_id"])]
        for item in source_delta.get("lawyer_notes") or []:
            if isinstance(item, dict) and item.get("note_id") in full_notes:
                base_notes[str(item["note_id"])] = full_notes[str(item["note_id"])]
        for item in source_delta.get("hearing_outcomes") or []:
            if isinstance(item, dict) and item.get("outcome_id") in full_hearing_outcomes:
                base_hearing_outcomes[str(item["outcome_id"])] = full_hearing_outcomes[str(item["outcome_id"])]
        for item in source_delta.get("representation_context") or []:
            if isinstance(item, dict) and item.get("source_id") in full_representation_context:
                base_representation_context[str(item["source_id"])] = full_representation_context[
                    str(item["source_id"])
                ]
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
            elif item.get("source_type") == "hearing_outcome":
                base_hearing_outcomes.pop(source_id, None)
            elif item.get("source_type") == "representation_context":
                base_representation_context.pop(source_id, None)
            elif item.get("source_type") == "court_snapshot":
                court_snapshot = None

        return {
            "court_snapshot": court_snapshot,
            "representation_context": sorted(
                base_representation_context.values(),
                key=lambda item: str(item.get("source_id") or ""),
            ),
            "documents": sorted(base_documents.values(), key=lambda item: str(item.get("source_id") or "")),
            "notes": sorted(base_notes.values(), key=lambda item: str(item.get("source_id") or "")),
            "hearing_outcomes": sorted(
                base_hearing_outcomes.values(),
                key=lambda item: str(item.get("source_id") or ""),
            ),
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
            "hearing_outcomes": max_notes,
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
                *(source_delta.get("hearing_outcomes") or []),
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
            ("hearing_outcomes", "outcome_id"),
            ("representation_context", "source_id"),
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
            "source_type": entry.get("source_type"),
            "source_hash": entry.get("source_hash"),
            "change_relevant_hash": entry.get("change_relevant_hash"),
            "content_hash": entry.get("content_hash"),
            "context_hash": entry.get("context_hash"),
            "processing_hash": entry.get("processing_hash"),
            "display_hash": entry.get("display_hash"),
            "fingerprint_version": entry.get("fingerprint_version"),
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
            if "brief_refresh_eligible" in metadata:
                item["brief_refresh_eligible"] = bool(metadata.get("brief_refresh_eligible"))
        return item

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
            "representation_context",
            "petitioners",
            "respondents",
            "next_date",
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
        for entry in sources.get("hearing_outcome") or []:
            states[str(entry.get("source_id"))] = {
                "trust": "lawyer_authored",
                "verified": True,
                "source_type": "hearing_outcome",
            }
        for entry in sources.get("court_snapshot") or []:
            states[str(entry.get("source_id"))] = {
                "trust": "provider_backed",
                "verified": True,
                "source_type": "court_snapshot",
            }
        for entry in sources.get("representation_context") or []:
            metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
            states[str(entry.get("source_id"))] = {
                "trust": "lawyer_confirmed",
                "verified": metadata.get("status") == "confirmed",
                "source_type": "representation_context",
                "status": metadata.get("status"),
            }
        return states
