"""Refresh-status and source-delta helpers for Legal intelligence briefs.

These helpers translate source-ledger deltas into the small status payload the UI
understands. They do not queue work and they do not call CE.
"""

from __future__ import annotations

from typing import Any

from models.verticals.legal.fingerprints import stable_hash
from services.verticals.legal.matters.source_context.court_signal_summary import (
    court_signal_count,
    highest_signal_severity,
)
from services.verticals.legal.matters.source_context.models import (
    REFRESH_RELEVANT_CHANGE_CLASSES,
    empty_source_delta_summary,
)
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummaryRefreshStatusMixin(LegalMatterAISummaryHostContract):
    """Build refresh status payloads and classify source deltas."""

    def _has_source_delta(self, source_delta: Any) -> bool:
        if not isinstance(source_delta, dict):
            return False
        return self._reviewable_source_delta_count(source_delta) > 0

    def _source_delta_summary(self, source_delta: dict[str, Any]) -> dict[str, Any]:
        summary = source_delta.get("source_delta_summary") if isinstance(source_delta, dict) else None
        return summary if isinstance(summary, dict) else empty_source_delta_summary()

    def _brief_source_status(self, source_delta: dict[str, Any]) -> str:
        if court_signal_count(source_delta):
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
        signal_count = int(court_signal_count(source_delta) or 0)
        if signal_count:
            return count + signal_count
        return count + sum(
            1
            for item in source_delta.get("court_snapshot_changes") or []
            if isinstance(item, dict) and item.get("change_class") in REFRESH_RELEVANT_CHANGE_CLASSES
        )

    def _source_delta_count(self, source_delta: dict[str, Any]) -> int:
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

    def _delta_refresh_summary_source_hash(
        self,
        *,
        full_manifest: dict[str, Any],
        source_delta_fingerprint: str | None,
        base_summary_id: str | None,
    ) -> str:
        """Hash only stable source identity/fingerprint fields for one refresh run.

        Source manifests carry timestamps for audit, but those timestamps can
        change during reconciliation without changing the evidence. This hash is
        the worker idempotency guard, so it must ignore display/audit churn and
        react only to source identity, fingerprints, delta hash, or base summary.
        """

        return stable_hash(
            {
                "source_manifest": self._source_manifest_hash_projection(full_manifest),
                "source_delta_fingerprint": source_delta_fingerprint,
                "base_summary_id": base_summary_id,
            }
        )

    def _source_manifest_hash_projection(self, manifest: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(manifest, dict):
            return {}

        def item_projection(item: Any) -> dict[str, Any]:
            if not isinstance(item, dict):
                return {}
            return {
                key: item.get(key)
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
                    "source_role",
                )
                if item.get(key) not in (None, "", [], {})
            }

        return {
            "court_snapshot": item_projection(manifest.get("court_snapshot")),
            "documents": sorted(
                [item_projection(item) for item in manifest.get("documents") or []],
                key=lambda item: (str(item.get("source_type") or ""), str(item.get("source_id") or "")),
            ),
            "notes": sorted(
                [item_projection(item) for item in manifest.get("notes") or []],
                key=lambda item: (str(item.get("source_type") or ""), str(item.get("source_id") or "")),
            ),
            "hearing_outcomes": sorted(
                [item_projection(item) for item in manifest.get("hearing_outcomes") or []],
                key=lambda item: (str(item.get("source_type") or ""), str(item.get("source_id") or "")),
            ),
            "representation_context": sorted(
                [item_projection(item) for item in manifest.get("representation_context") or []],
                key=lambda item: (str(item.get("source_type") or ""), str(item.get("source_id") or "")),
            ),
        }

    def _refresh_status_payload(
        self,
        *,
        refresh_status: str,
        latest_summary: dict[str, Any],
        summary: dict[str, Any] | None,
        source_delta: dict[str, Any],
        can_refresh: bool,
        refresh_mode: str,
        brief_source_status: str,
        research_policy: str | None,
        research_recommendation: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "refresh_status": refresh_status,
            "latest_summary_id": latest_summary.get("summary_id"),
            "summary_id": (summary or {}).get("summary_id"),
            "base_summary_id": latest_summary.get("summary_id"),
            "source_delta_count": self._source_delta_count(source_delta),
            "source_change_types": self._source_delta_types(source_delta),
            "can_refresh": can_refresh,
            "refresh_mode": refresh_mode,
            "generation_mode": (summary or {}).get("generation_mode"),
            "research_policy": research_policy or (summary or {}).get("research_policy"),
            "brief_source_status": brief_source_status,
            "source_delta_summary": self._source_delta_summary(source_delta),
            "research_recommendation": research_recommendation,
            "brief_change_summary": (summary or {}).get("brief_change_summary"),
            "court_signal_count": court_signal_count(source_delta),
            "highest_signal_severity": highest_signal_severity(source_delta),
            "reviewable_source_delta_count": self._reviewable_source_delta_count(source_delta),
        }

    def _empty_refresh_status(
        self,
        *,
        refresh_status: str,
        summary_id: str | None = None,
        can_refresh: bool = False,
        refresh_mode: str = "no_new_sources",
        generation_mode: str | None = None,
        research_policy: str | None = None,
        source_delta_count: int = 0,
        source_change_types: list[str] | None = None,
    ) -> dict[str, Any]:
        return {
            "refresh_status": refresh_status,
            "latest_summary_id": None,
            "summary_id": summary_id,
            "base_summary_id": None,
            "source_delta_count": source_delta_count,
            "source_change_types": source_change_types or [],
            "can_refresh": can_refresh,
            "refresh_mode": refresh_mode,
            "generation_mode": generation_mode,
            "research_policy": research_policy,
            "brief_source_status": "clean",
            "source_delta_summary": empty_source_delta_summary(),
            "research_recommendation": self._empty_research_recommendation(),
            "brief_change_summary": None,
            "court_signal_count": 0,
            "highest_signal_severity": None,
            "reviewable_source_delta_count": 0,
        }
