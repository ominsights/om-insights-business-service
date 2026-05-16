"""Legal readiness source snapshot and source-list methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.readiness.dependencies import *


class LegalReadinessSourcesMixin:
    """Internal workflow slice mixed into the Legal service facade."""

    def source_refs_from_snapshot(
        self,
        snapshot: dict[str, Any],
        matter: dict[str, Any],
    ) -> list[dict[str, Any]]:
        normalized = snapshot.get("normalized_payload") or {}
        return self._readiness_source_list(
            matter,
            normalized.get("timeline_events") or [],
            normalized.get("obligation_candidates") or [],
            normalized.get("change_signals") or [],
            [],
            snapshot,
        )

    def _source_snapshot_for_packet(
        self,
        business_id: str,
        matter: dict[str, Any],
    ) -> dict[str, Any] | None:
        snapshot_id = matter.get("import_snapshot_id")
        if not snapshot_id:
            return None
        snapshot = self.import_repository.find_by_id(
            business_id,
            snapshot_id,
            include_expired=True,
        )
        if not snapshot or snapshot.get("matter_id") not in {
            None,
            matter.get("matter_id"),
        }:
            return None
        return snapshot

    def _readiness_source_list(
        self,
        matter: dict[str, Any],
        timeline: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
        change_signals: list[dict[str, Any]],
        documents: list[dict[str, Any]],
        snapshot: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        sources: list[dict[str, Any]] = []
        snapshot_id = matter.get("import_snapshot_id")
        retained_until = snapshot.get("expires_at") if snapshot else None
        provider = matter.get("import_provider") or "ominsights"
        matter_source_type = LegalSourceType.matter_field.value

        matter_fields = [
            ("matter:title", matter_source_type, "Matter title", matter.get("title")),
            (
                "matter:court_name",
                matter_source_type,
                "Court name",
                matter.get("court_name"),
            ),
            (
                "matter:status",
                matter_source_type,
                "Matter status",
                matter.get("status"),
            ),
            (
                "matter:next_date",
                matter_source_type,
                "Next hearing date",
                matter.get("next_date"),
            ),
            (
                "matter:cnr_number",
                matter_source_type,
                "CNR number",
                matter.get("cnr_number"),
            ),
        ]
        for source_ref, source_type, title, value in matter_fields:
            if not value:
                continue
            sources.append(
                self._source_entry(
                    source_ref=source_ref,
                    source_type=source_type,
                    provider=provider,
                    title=title,
                    snapshot_id=snapshot_id,
                    retained_until=retained_until,
                    excerpt=str(value) if value else None,
                )
            )

        for event in timeline:
            source_ref = event.get("source_ref") or f"timeline:{event.get('event_id')}"
            sources.append(
                self._source_entry(
                    source_ref=source_ref,
                    source_type="timeline_event",
                    provider=provider,
                    title=event.get("title")
                    or event.get("event_type")
                    or "Timeline event",
                    snapshot_id=event.get("source_snapshot_id") or snapshot_id,
                    retained_until=retained_until,
                    excerpt=event.get("description"),
                )
            )

        for obligation in obligations:
            source_ref = (
                obligation.get("source_ref")
                or f"obligation:{obligation.get('action_id')}"
            )
            sources.append(
                self._source_entry(
                    source_ref=source_ref,
                    source_type="obligation",
                    provider=provider,
                    title=obligation.get("description") or "Obligation",
                    document_id=obligation.get("source_document_id"),
                    snapshot_id=obligation.get("source_snapshot_id") or snapshot_id,
                    retained_until=retained_until,
                    excerpt=obligation.get("proof_required"),
                )
            )

        for document in documents:
            document_id = document.get("document_id")
            if not document_id:
                continue
            sources.append(
                self._source_entry(
                    source_ref=f"document:{document_id}",
                    source_type="uploaded_document",
                    provider="ominsights",
                    title=document.get("filename") or "Linked document",
                    document_id=document_id,
                    excerpt=document.get("role"),
                )
            )

        for signal in change_signals:
            source_ref = (
                signal.get("source_ref") or f"change_signal:{signal.get('change_id')}"
            )
            sources.append(
                self._source_entry(
                    source_ref=source_ref,
                    source_type=LegalSourceType.change_signal.value,
                    provider=provider,
                    title=signal.get("title") or "Change signal",
                    snapshot_id=signal.get("source_snapshot_id") or snapshot_id,
                    retained_until=retained_until,
                    excerpt=signal.get("description"),
                )
            )

        seen: set[str] = set()
        unique_sources: list[dict[str, Any]] = []
        for source in sources:
            key = source["source_ref"]
            if key in seen:
                continue
            seen.add(key)
            unique_sources.append(source)
        return unique_sources

    def _source_entry(
        self,
        *,
        source_ref: str,
        source_type: str,
        provider: str,
        title: str,
        document_id: str | None = None,
        snapshot_id: str | None = None,
        retained_until: Any | None = None,
        excerpt: str | None = None,
    ) -> dict[str, Any]:
        if source_type not in READINESS_SOURCE_TYPES:
            raise ValueError(f"Unsupported legal readiness source_type: {source_type}")
        return {
            "source_ref": source_ref,
            "source_type": source_type,
            "provider": (
                provider
                if provider in {"ecourts_india", "indian_kanoon", "ominsights"}
                else "ominsights"
            ),
            "title": title,
            "document_id": document_id,
            "snapshot_id": snapshot_id,
            "retained_until": (
                retained_until.isoformat()
                if isinstance(retained_until, datetime)
                else retained_until
            ),
            "excerpt": excerpt,
        }
