"""Classify Legal source-ledger deltas into brief-refresh meaning.

This is intentionally stricter than "hash changed." The lawyer-facing brief
refresh signal should appear only when the current source set can make the last
completed brief stale or incomplete.

Production-learning rule:
if lawyers repeatedly ignore a refresh class, or refresh a brief and no useful
brief delta appears, tighten the classification here. If lawyers report stale
briefs while this says clean, add a source type or fingerprint rule. Do not make
Angular inspect raw deltas or decide source materiality.
"""

from __future__ import annotations

from typing import Any

from models.verticals.legal.fingerprints import stable_hash
from services.verticals.legal.matters.source_context.court_signal_summary import court_signal_count
from services.verticals.legal.matters.source_context.fingerprint import is_system_generated_import_note_source
from services.verticals.legal.matters.source_context.headline import brief_source_delta_headline
from services.verticals.legal.matters.source_context.models import (
    LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION,
    REFRESH_RELEVANT_CHANGE_CLASSES,
    LegalBriefSourceDeltaSummary,
)


class MatterSourceDeltaClassifier:
    """Compare current source fingerprints to the last completed brief manifest."""

    def classify(
        self,
        *,
        base_summary: dict[str, Any],
        current_sources: dict[str, list[dict[str, Any]]],
        source_manifest: dict[str, Any],
    ) -> dict[str, Any]:
        base_manifest_value = base_summary.get("source_manifest")
        base_manifest = base_manifest_value if isinstance(base_manifest_value, dict) else {}
        documents = self._changed_sources(
            current_sources.get("uploaded_document") or [],
            base_manifest.get("documents"),
            delta_builder=lambda item, previous: self._document_delta(
                item,
                previous,
                base_summary=base_summary,
            ),
        )
        notes = self._changed_sources(
            current_sources.get("lawyer_note") or [],
            base_manifest.get("notes"),
            delta_builder=self._note_delta,
        )
        hearing_outcomes = self._changed_sources(
            current_sources.get("hearing_outcome") or [],
            base_manifest.get("hearing_outcomes"),
            delta_builder=self._hearing_outcome_delta,
        )
        representation_context = self._changed_sources(
            current_sources.get("representation_context") or [],
            base_manifest.get("representation_context"),
            delta_builder=self._representation_context_delta,
        )
        court_changes = self._court_snapshot_changes(
            current_sources=current_sources,
            base_manifest=base_manifest,
        )
        removed_sources = self._removed_sources(base_manifest=base_manifest, source_manifest=source_manifest)
        quiet_changes = [
            *[item for item in documents if item.get("change_class") == "quiet_metadata_changed"],
            *[item for item in notes if item.get("change_class") == "quiet_metadata_changed"],
            *[item for item in hearing_outcomes if item.get("change_class") == "quiet_metadata_changed"],
        ]
        documents = [item for item in documents if item.get("change_class") != "quiet_metadata_changed"]
        notes = [item for item in notes if item.get("change_class") != "quiet_metadata_changed"]
        hearing_outcomes = [
            item for item in hearing_outcomes if item.get("change_class") != "quiet_metadata_changed"
        ]
        delta_payload = {
            "documents": documents,
            "lawyer_notes": notes,
            "hearing_outcomes": hearing_outcomes,
            "representation_context": representation_context,
            "court_snapshot_changes": court_changes,
            "removed_sources": removed_sources,
            "quiet_changes": quiet_changes,
        }
        summary = self._summary(delta_payload)
        refs: list[dict[str, Any]] = []
        for item in [
            *documents,
            *notes,
            *hearing_outcomes,
            *representation_context,
            *court_changes,
            *removed_sources,
        ]:
            refs.extend(item.get("source_refs") or [])
        return {
            "delta_hash": self._delta_hash(delta_payload),
            **delta_payload,
            "source_refs": refs,
            "source_manifest_after_delta": source_manifest,
            "source_delta_summary": summary,
        }

    def _changed_sources(
        self,
        current_items: list[dict[str, Any]],
        base_items: Any,
        *,
        delta_builder,
    ) -> list[dict[str, Any]]:
        base_lookup = self._manifest_lookup(base_items)
        result: list[dict[str, Any]] = []
        for item in current_items:
            source_id = str(item.get("source_id") or "")
            previous = base_lookup.get(source_id)
            delta = delta_builder(item, previous)
            if delta:
                result.append(delta)
        result.sort(key=lambda value: str(value.get("source_id") or value.get("document_id") or ""))
        return result

    def _document_delta(
        self,
        item: dict[str, Any],
        previous: dict[str, Any] | None,
        *,
        base_summary: dict[str, Any],
    ) -> dict[str, Any] | None:
        change_class = self._document_change_class(item, previous, base_summary=base_summary)
        if not change_class:
            return None
        source_id = item.get("source_id")
        return {
            "source_id": source_id,
            "document_id": source_id,
            "title": item.get("title"),
            "role": item.get("source_role"),
            "source_hash": item.get("source_hash"),
            "change_relevant_hash": item.get("change_relevant_hash"),
            "change_class": change_class,
            "linked_at": item.get("linked_at"),
            "updated_at": item.get("updated_at"),
            "source_refs": [{"type": "uploaded_document", "source_id": source_id, "label": item.get("title")}],
            "metadata": item.get("metadata") or {},
        }

    def _document_change_class(
        self,
        item: dict[str, Any],
        previous: dict[str, Any] | None,
        *,
        base_summary: dict[str, Any],
    ) -> str | None:
        state = ((item.get("metadata") or {}).get("processing_state") or "").strip()
        same_import_material = self._is_initial_import_provider_material(item, base_summary=base_summary)
        if state == "pending" and not previous:
            return "initial_import_settling" if same_import_material else "evidence_pending"
        if state in {"failed", "completed_without_chunks"} and not previous:
            return None
        if not previous:
            return "initial_import_material_ready" if same_import_material else "source_added"
        version_delta = self._version_delta(item, previous)
        if version_delta:
            return version_delta
        if self._relevant_hash(item) == self._relevant_hash(previous):
            return "quiet_metadata_changed" if item.get("source_hash") != previous.get("source_hash") else None
        if item.get("processing_hash") != previous.get("processing_hash"):
            if state in {"failed", "completed_without_chunks"}:
                return None
            if state == "searchable":
                return "initial_import_material_ready" if same_import_material else "processing_enriched"
            return "initial_import_settling" if same_import_material else "evidence_pending"
        if item.get("context_hash") != previous.get("context_hash"):
            return "context_changed"
        if item.get("content_hash") != previous.get("content_hash"):
            return "content_changed"
        return "content_changed"

    def _note_delta(self, item: dict[str, Any], previous: dict[str, Any] | None) -> dict[str, Any] | None:
        change_class = self._text_source_change_class(item, previous)
        if not change_class:
            return None
        source_id = item.get("source_id")
        return {
            "source_id": source_id,
            "note_id": source_id,
            "title": item.get("title"),
            "source_hash": item.get("source_hash"),
            "change_relevant_hash": item.get("change_relevant_hash"),
            "change_class": change_class,
            "updated_at": item.get("updated_at"),
            "text_excerpt": (item.get("metadata") or {}).get("text_excerpt"),
            "source_refs": [{"type": "lawyer_note", "source_id": source_id, "label": item.get("title")}],
            "metadata": item.get("metadata") or {},
        }

    def _hearing_outcome_delta(self, item: dict[str, Any], previous: dict[str, Any] | None) -> dict[str, Any] | None:
        change_class = self._text_source_change_class(item, previous)
        if not change_class:
            return None
        source_id = item.get("source_id")
        return {
            "source_id": source_id,
            "outcome_id": source_id,
            "title": item.get("title"),
            "source_hash": item.get("source_hash"),
            "change_relevant_hash": item.get("change_relevant_hash"),
            "change_class": change_class,
            "updated_at": item.get("updated_at"),
            "source_refs": [{"type": "hearing_outcome", "source_id": source_id, "label": item.get("title")}],
            "metadata": item.get("metadata") or {},
        }

    def _representation_context_delta(
        self, item: dict[str, Any], previous: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        change_class = self._text_source_change_class(item, previous)
        if not change_class:
            return None
        source_id = item.get("source_id")
        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        return {
            "source_type": "representation_context",
            "source_id": source_id,
            "title": item.get("title"),
            "source_hash": item.get("source_hash"),
            "change_relevant_hash": item.get("change_relevant_hash"),
            "change_class": "context_changed" if change_class in {"source_added", "content_changed"} else change_class,
            "updated_at": item.get("updated_at"),
            "source_refs": [{"type": "representation_context", "source_id": source_id, "label": item.get("title")}],
            "metadata": metadata,
        }

    def _text_source_change_class(self, item: dict[str, Any], previous: dict[str, Any] | None) -> str | None:
        if not previous:
            return "source_added"
        version_delta = self._version_delta(item, previous)
        if version_delta:
            return version_delta
        if self._relevant_hash(item) == self._relevant_hash(previous):
            return "quiet_metadata_changed" if item.get("source_hash") != previous.get("source_hash") else None
        if item.get("context_hash") != previous.get("context_hash"):
            return "context_changed"
        return "content_changed"

    def _court_snapshot_changes(
        self,
        *,
        current_sources: dict[str, list[dict[str, Any]]],
        base_manifest: dict[str, Any],
    ) -> list[dict[str, Any]]:
        current = (current_sources.get("court_snapshot") or [])[:1]
        if not current:
            return []
        item = current[0]
        previous = base_manifest.get("court_snapshot") if isinstance(base_manifest, dict) else None
        if not isinstance(previous, dict):
            return [self._court_delta(item, "court_record_changed")]
        if self._brief_refresh_ineligible(item):
            return []
        existing_signal_keys = set(previous.get("summary_relevant_signal_keys") or [])
        new_signal_keys = self._court_signal_keys(item) - existing_signal_keys
        if new_signal_keys:
            return [self._court_delta(item, "court_record_changed")]
        if self._relevant_hash(item) != self._relevant_hash(previous):
            return [self._court_delta(item, "court_record_changed")]
        return []

    def _court_delta(self, item: dict[str, Any], change_class: str) -> dict[str, Any]:
        source_id = item.get("source_id")
        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        signals = [
            self._court_signal_delta(source_id, signal)
            for signal in metadata.get("summary_relevant_signals") or []
        ]
        signals = [signal for signal in signals if signal]
        source_refs = [{"type": "court_snapshot", "source_id": source_id, "label": item.get("title")}]
        for signal in signals:
            source_refs.extend(signal.get("source_refs") or [])
        return {
            "source_id": source_id,
            "snapshot_id": source_id,
            "title": item.get("title"),
            "source_hash": item.get("source_hash"),
            "change_relevant_hash": item.get("change_relevant_hash"),
            "change_class": change_class,
            "updated_at": item.get("updated_at"),
            "change_signals": signals,
            "source_refs": source_refs,
            "refresh_recommendation": metadata.get("refresh_recommendation"),
            "highest_signal_severity": metadata.get("highest_signal_severity"),
            "metadata": {key: value for key, value in metadata.items() if key != "summary_relevant_signals"},
        }

    def _removed_sources(
        self,
        *,
        base_manifest: dict[str, Any],
        source_manifest: dict[str, Any],
    ) -> list[dict[str, Any]]:
        removed: list[dict[str, Any]] = []
        for manifest_key, source_type in (
            ("documents", "uploaded_document"),
            ("notes", "lawyer_note"),
            ("hearing_outcomes", "hearing_outcome"),
            ("representation_context", "representation_context"),
        ):
            removed.extend(
                self._removed_manifest_items(
                    base_items=base_manifest.get(manifest_key),
                    current_items=source_manifest.get(manifest_key),
                    source_type=source_type,
                )
            )
        removed.sort(key=lambda item: (str(item.get("source_type") or ""), str(item.get("source_id") or "")))
        return removed

    def _removed_manifest_items(self, *, base_items: Any, current_items: Any, source_type: str) -> list[dict[str, Any]]:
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
            and not self._ignored_removed_source(item, source_type=source_type)
        ]

    @staticmethod
    def _ignored_removed_source(item: dict[str, Any], *, source_type: str) -> bool:
        return source_type == "lawyer_note" and is_system_generated_import_note_source(item)

    def _removed_manifest_item(self, item: dict[str, Any], *, source_type: str) -> dict[str, Any]:
        source_id = item.get("source_id")
        return {
            "source_type": source_type,
            "source_id": source_id,
            "title": item.get("title"),
            "source_hash": item.get("source_hash"),
            "change_relevant_hash": item.get("change_relevant_hash"),
            "change_class": "source_removed",
            "previously_linked_at": item.get("linked_at"),
            "previously_updated_at": item.get("updated_at"),
            "reason": "source_no_longer_linked",
            "source_refs": [{"type": source_type, "source_id": source_id, "label": item.get("title")}],
        }

    def _summary(self, delta: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        flat = [
            *delta.get("documents", []),
            *delta.get("lawyer_notes", []),
            *delta.get("hearing_outcomes", []),
            *delta.get("representation_context", []),
            *delta.get("court_snapshot_changes", []),
            *delta.get("removed_sources", []),
            *delta.get("quiet_changes", []),
        ]
        summary = LegalBriefSourceDeltaSummary(
            added_count=self._count(flat, "source_added"),
            removed_count=self._count(flat, "source_removed"),
            content_changed_count=self._count(flat, "content_changed"),
            context_changed_count=self._count(flat, "context_changed"),
            processing_enriched_count=self._count(flat, "processing_enriched"),
            initial_import_settling_count=self._count(flat, "initial_import_settling"),
            initial_import_material_ready_count=self._count(flat, "initial_import_material_ready"),
            quiet_count=self._count(flat, "quiet_metadata_changed"),
            court_signal_count=court_signal_count(delta),
        ).model_dump(mode="json")
        summary["headline"] = self._headline_for_summary(summary, flat)
        summary["primary_change_type"] = self._primary_change_type(flat)
        summary["attention_level"] = self._attention_level(flat)
        return summary

    def _headline_for_summary(self, summary: dict[str, Any], flat: list[dict[str, Any]]) -> str:
        if any(item.get("change_class") == "policy_reclassified" for item in flat):
            return "Brief analysis rules improved. Refresh recommended."
        if int(summary.get("court_signal_count") or 0):
            return brief_source_delta_headline(summary)
        if any(item.get("change_class") == "initial_import_material_ready" for item in flat):
            return "Imported court order text is ready to add to this brief."
        if any(item.get("change_class") == "initial_import_settling" for item in flat):
            return "Imported court material is still being incorporated."
        if any(item.get("change_class") == "evidence_pending" for item in flat) and not self._reviewable_count(flat):
            return "Linked document text is still being prepared."
        return brief_source_delta_headline(summary)

    def _primary_change_type(self, flat: list[dict[str, Any]]) -> str | None:
        for change_type in (
            "court_record_changed",
            "initial_import_material_ready",
            "processing_enriched",
            "content_changed",
            "source_added",
            "source_removed",
            "context_changed",
            "initial_import_settling",
            "evidence_pending",
            "policy_reclassified",
        ):
            if any(item.get("change_class") == change_type for item in flat):
                return change_type
        return None

    def _attention_level(self, flat: list[dict[str, Any]]) -> str:
        if any(item.get("change_class") in REFRESH_RELEVANT_CHANGE_CLASSES for item in flat):
            return "action"
        if any(item.get("change_class") in {"evidence_pending", "initial_import_settling"} for item in flat):
            return "info"
        return "none"

    def _reviewable_count(self, flat: list[dict[str, Any]]) -> int:
        return sum(1 for item in flat if item.get("change_class") in REFRESH_RELEVANT_CHANGE_CLASSES)

    def _count(self, flat: list[dict[str, Any]], change_class: str) -> int:
        return sum(1 for item in flat if item.get("change_class") == change_class)

    def _delta_hash(self, delta: dict[str, list[dict[str, Any]]]) -> str:
        """Hash only the durable meaning of a source delta.

        `updated_at`, source labels, and trace refs can move when the lawyer
        reloads a matter or when reconciliation rewrites ledger rows. Those
        values are useful for display and audit, but they must not create a new
        brief-refresh job for the same underlying source change.
        """

        return stable_hash(
            {
                key: [self._stable_delta_item(item) for item in delta.get(key) or []]
                for key in (
                    "documents",
                    "lawyer_notes",
                    "hearing_outcomes",
                    "representation_context",
                    "court_snapshot_changes",
                    "removed_sources",
                    "quiet_changes",
                )
            }
        )

    def _stable_delta_item(self, item: dict[str, Any]) -> dict[str, Any]:
        signals = item.get("change_signals") if isinstance(item.get("change_signals"), list) else []
        signal_keys = sorted(
            str(signal.get("resolution_key") or signal.get("change_id"))
            for signal in signals
            if isinstance(signal, dict) and (signal.get("resolution_key") or signal.get("change_id"))
        )
        return {
            key: value
            for key, value in {
                "source_type": item.get("source_type"),
                "source_id": item.get("source_id"),
                "document_id": item.get("document_id"),
                "note_id": item.get("note_id"),
                "outcome_id": item.get("outcome_id"),
                "snapshot_id": item.get("snapshot_id"),
                "change_class": item.get("change_class"),
                "source_hash": item.get("source_hash"),
                "change_relevant_hash": item.get("change_relevant_hash"),
                "signal_keys": signal_keys,
            }.items()
            if value not in (None, "", [], {})
        }

    def _version_delta(self, item: dict[str, Any], previous: dict[str, Any]) -> str | None:
        previous_version = previous.get("fingerprint_version") or previous.get("metadata", {}).get(
            "fingerprint_version"
        )
        current_version = item.get("fingerprint_version") or LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION
        if previous_version and previous_version != current_version:
            return "policy_reclassified"
        return None

    def _relevant_hash(self, item: dict[str, Any]) -> str | None:
        return item.get("change_relevant_hash") or item.get("source_hash")

    def _manifest_lookup(self, items: Any) -> dict[str, dict[str, Any]]:
        if not isinstance(items, list):
            return {}
        return {
            str(item.get("source_id")): item
            for item in items
            if isinstance(item, dict) and item.get("source_id")
        }

    def _is_initial_import_provider_material(
        self,
        item: dict[str, Any],
        *,
        base_summary: dict[str, Any],
    ) -> bool:
        """Whether a document belongs to the same provider import as the base brief.

        This is the trust-boundary distinction the UI cannot safely infer. A
        court order PDF downloaded during import is part of the initial import
        settling lifecycle; a later lawyer upload or later provider material is
        normal source drift and should keep the stronger refresh language.
        """

        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        source = str(metadata.get("source") or "").strip()
        origin = str(metadata.get("source_origin") or metadata.get("legal_source_origin") or "").strip()
        provider = str(metadata.get("source_provider") or "").strip()
        item_snapshot_id = str(metadata.get("source_snapshot_id") or metadata.get("import_snapshot_id") or "").strip()
        base_snapshot_id = self._base_import_snapshot_id(base_summary)
        if not item_snapshot_id or not base_snapshot_id or item_snapshot_id != base_snapshot_id:
            return False
        if source == "provider_auto_download":
            return True
        return origin == "provider_import" and provider in {"ecourts_india", ""}

    def _base_import_snapshot_id(self, base_summary: dict[str, Any]) -> str:
        direct = str(base_summary.get("source_snapshot_id") or "").strip()
        if direct:
            return direct
        manifest = base_summary.get("source_manifest") if isinstance(base_summary.get("source_manifest"), dict) else {}
        court_snapshot = manifest.get("court_snapshot") if isinstance(manifest.get("court_snapshot"), dict) else {}
        source_id = str(court_snapshot.get("source_id") or "").strip()
        if source_id:
            return source_id
        metadata = court_snapshot.get("metadata") if isinstance(court_snapshot.get("metadata"), dict) else {}
        return str(metadata.get("source_snapshot_id") or metadata.get("import_snapshot_id") or "").strip()

    def _court_signal_keys(self, entry: dict[str, Any]) -> set[str]:
        metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
        keys: set[str] = set()
        for signal in metadata.get("summary_relevant_signals") or []:
            if isinstance(signal, dict):
                value = signal.get("resolution_key") or signal.get("change_id")
                if value:
                    keys.add(str(value))
        return keys

    def _brief_refresh_ineligible(self, entry: dict[str, Any]) -> bool:
        metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
        value = metadata.get("brief_refresh_eligible", entry.get("brief_refresh_eligible"))
        refresh_reason = metadata.get("refresh_reason", entry.get("refresh_reason"))
        return refresh_reason == "court_refresh" and value is False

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
