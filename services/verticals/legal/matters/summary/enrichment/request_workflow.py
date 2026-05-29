"""Request-side orchestration for Legal matter summary enrichment."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from shared_layer.logging import StructuredLogger

from models.verticals.legal.fingerprints import enrichment_summary_input_hash
from services.verticals.legal.matters.source_context.collector import MatterSourceCollector
from services.verticals.legal.matters.source_context.court_signal_summary import (
    court_refresh_mode_from_delta,
    court_signal_count,
    highest_signal_severity,
)
from services.verticals.legal.matters.source_context.models import empty_source_delta_summary
from services.verticals.legal.matters.source_context.packet_builder import MatterSourcePacketBuilder
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract

logger = StructuredLogger.get_logger("business-service")


class LegalMatterAISummaryEnrichmentRequestWorkflowMixin(LegalMatterAISummaryHostContract):
    """Create or replay durable source-backed summary enrichment runs."""

    def request_matter_ai_summary_enrichment(
        self,
        *,
        business_id: str,
        matter_id: str,
        generated_by: str | None,
    ) -> dict[str, Any]:
        if not self.matter_ai_summary_repository:
            raise ValueError("Legal matter AI summary repository is not configured")
        matter = self._get_matter_or_raise(business_id, matter_id)
        self._reconcile_matter_sources(business_id=business_id, matter=matter)
        matter = self._get_matter_or_raise(business_id, matter_id)
        self._fail_timed_out_started_matter_ai_summary_runs(business_id=business_id, matter_id=matter_id)
        base_summary = self.matter_ai_summary_repository.find_latest_completed(
            business_id=business_id,
            matter_id=matter_id,
        )
        if not base_summary:
            return self._request_initial_summary_retry(
                business_id=business_id,
                matter=matter,
                generated_by=generated_by,
            )

        packet, _full_manifest, source_delta, covered_manifest = self._build_matter_source_context(
            business_id=business_id,
            matter=matter,
            base_summary=base_summary,
        )
        if not self._has_source_delta(source_delta):
            status = self._brief_source_status(source_delta)
            self.repository.mark_brief_source_delta(business_id, matter_id, pending_count=0, status=status)
            return {
                "refresh_status": "no_new_sources",
                "latest_summary_id": base_summary.get("summary_id"),
                "summary_id": None,
                "base_summary_id": base_summary.get("summary_id"),
                "source_delta_count": self._source_delta_count(source_delta),
                "source_change_types": self._source_delta_types(source_delta),
                "can_refresh": False,
                "refresh_mode": "no_new_sources",
                "brief_source_status": status,
                "source_delta_summary": self._source_delta_summary(source_delta),
                "court_signal_count": 0,
                "highest_signal_severity": None,
                "reviewable_source_delta_count": 0,
            }

        refresh_mode = court_refresh_mode_from_delta(source_delta)
        if refresh_mode == "court_refresh_required":
            return self._request_court_refresh_summary_generation(
                business_id=business_id,
                matter=matter,
                base_summary=base_summary,
                source_delta=source_delta,
                generated_by=generated_by,
            )
        if refresh_mode == "research_refresh_suggested":
            count = self._reviewable_source_delta_count(source_delta)
            source_count = self._source_delta_count(source_delta)
            status = self._brief_source_status(source_delta)
            self.repository.mark_brief_source_delta(business_id, matter_id, pending_count=count, status=status)
            return {
                "refresh_status": "research_refresh_suggested",
                "latest_summary_id": base_summary.get("summary_id"),
                "summary_id": None,
                "base_summary_id": base_summary.get("summary_id"),
                "source_delta_count": source_count,
                "source_change_types": self._source_delta_types(source_delta),
                "can_refresh": False,
                "refresh_mode": "research_refresh_suggested",
                "brief_source_status": status,
                "source_delta_summary": self._source_delta_summary(source_delta),
                "court_signal_count": court_signal_count(source_delta),
                "highest_signal_severity": highest_signal_severity(source_delta),
                "reviewable_source_delta_count": count,
            }

        delta_document_ids = [
            str(item.get("document_id"))
            for item in source_delta.get("documents") or []
            if isinstance(item, dict) and item.get("document_id")
        ]
        delta_note_ids = [
            str(item.get("note_id"))
            for item in source_delta.get("lawyer_notes") or []
            if isinstance(item, dict) and item.get("note_id")
        ]
        delta_hearing_outcome_ids = [
            str(item.get("outcome_id"))
            for item in source_delta.get("hearing_outcomes") or []
            if isinstance(item, dict) and item.get("outcome_id")
        ]
        delta_court_snapshot_ids = [
            str(item.get("snapshot_id"))
            for item in source_delta.get("court_snapshot_changes") or []
            if isinstance(item, dict) and item.get("snapshot_id")
        ]
        delta_removed_source_ids = [
            str(item.get("source_id"))
            for item in source_delta.get("removed_sources") or []
            if isinstance(item, dict) and item.get("source_id")
        ]
        summary_input_hash = enrichment_summary_input_hash(
            base_summary_id=str(base_summary["summary_id"]),
            source_delta_hash=str(source_delta["delta_hash"]),
            delta_document_ids=delta_document_ids,
            delta_note_ids=delta_note_ids,
            delta_hearing_outcome_ids=delta_hearing_outcome_ids,
            delta_court_snapshot_ids=delta_court_snapshot_ids,
            delta_removed_source_ids=delta_removed_source_ids,
        )
        summary, created = self.matter_ai_summary_repository.create_or_get_pending(
            business_id=business_id,
            matter_id=matter_id,
            source_snapshot_id=base_summary.get("source_snapshot_id"),
            summary_source_hash=base_summary.get("summary_source_hash") or summary_input_hash,
            generated_by=generated_by,
            generation_mode="enrichment",
            summary_input_hash=summary_input_hash,
            base_summary_id=base_summary["summary_id"],
            source_delta_hash=source_delta["delta_hash"],
            source_manifest=covered_manifest,
            refresh_reason="summary_enrichment",
        )
        self.repository.mark_brief_source_delta(
            business_id,
            matter_id,
            pending_count=self._reviewable_source_delta_count(source_delta),
            status=self._brief_source_status(source_delta),
        )
        if not created and summary.get("status") == "completed":
            return self._enrichment_refresh_status(summary, base_summary, source_delta, "completed")
        if not created and summary.get("status") == "pending" and summary.get("queued_at"):
            return self._enrichment_refresh_status(summary, base_summary, source_delta, "pending")
        self._queue_matter_ai_summary_enrichment(summary, source_delta)
        dispatched = (
            self.matter_ai_summary_repository.find_by_id(
                business_id=business_id,
                summary_id=summary["summary_id"],
            )
            or summary
        )
        if dispatched.get("status") == "failed":
            return self._enrichment_refresh_status(dispatched, base_summary, source_delta, "failed")
        if dispatched.get("queued_at"):
            return self._enrichment_refresh_status(dispatched, base_summary, source_delta, "queued")
        return self._enrichment_refresh_status(dispatched, base_summary, source_delta, "pending")

    def get_matter_ai_summary_status(self, *, business_id: str, matter_id: str) -> dict[str, Any]:
        if not self.matter_ai_summary_repository:
            raise ValueError("Legal matter AI summary repository is not configured")
        matter = self._get_matter_or_raise(business_id, matter_id)
        self._reconcile_matter_sources(business_id=business_id, matter=matter)
        matter = self._get_matter_or_raise(business_id, matter_id)
        self._fail_timed_out_started_matter_ai_summary_runs(business_id=business_id, matter_id=matter_id)
        latest = self.matter_ai_summary_repository.find_latest_completed(
            business_id=business_id,
            matter_id=matter_id,
        )
        if not latest:
            latest_run = self.matter_ai_summary_repository.find_latest(
                business_id=business_id,
                matter_id=matter_id,
                include_stale=False,
            )
            if self._can_retry_initial_summary(
                business_id=business_id,
                matter=matter,
                latest_run=latest_run,
            ):
                return {
                    "latest_summary_id": None,
                    "summary_id": latest_run.get("summary_id") if latest_run else None,
                    "base_summary_id": None,
                    "refresh_status": "failed",
                    "source_delta_count": 1,
                    "source_change_types": ["court_snapshot"],
                    "can_refresh": True,
                    "refresh_mode": "initial_retry_required",
                    "brief_source_status": "clean",
                    "source_delta_summary": empty_source_delta_summary(),
                    "court_signal_count": 0,
                    "highest_signal_severity": None,
                    "reviewable_source_delta_count": 0,
                }
            return {
                "latest_summary_id": None,
                "source_delta_count": 0,
                "source_change_types": [],
                "can_refresh": False,
                "refresh_mode": "no_new_sources",
                "brief_source_status": "clean",
                "source_delta_summary": empty_source_delta_summary(),
                "court_signal_count": 0,
                "highest_signal_severity": None,
                "reviewable_source_delta_count": 0,
            }
        _packet, _full_manifest, source_delta, _covered_manifest = self._build_matter_source_context(
            business_id=business_id,
            matter=matter,
            base_summary=latest,
        )
        count = self._reviewable_source_delta_count(source_delta)
        source_count = self._source_delta_count(source_delta)
        return {
            "latest_summary_id": latest.get("summary_id"),
            "source_delta_count": source_count,
            "source_change_types": self._source_delta_types(source_delta),
            "can_refresh": count > 0,
            "refresh_mode": court_refresh_mode_from_delta(source_delta),
            "brief_source_status": self._brief_source_status(source_delta),
            "source_delta_summary": self._source_delta_summary(source_delta),
            "court_signal_count": court_signal_count(source_delta),
            "highest_signal_severity": highest_signal_severity(source_delta),
            "reviewable_source_delta_count": count,
        }

    def _fail_timed_out_started_matter_ai_summary_runs(self, *, business_id: str, matter_id: str) -> int:
        if not self.matter_ai_summary_repository:
            return 0
        timeout_seconds = self._matter_ai_summary_started_run_timeout_seconds()
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=timeout_seconds)
        failure_reason = (
            "Matter intelligence refresh did not finish inside the worker timeout window. "
            "Retry after confirming Context Engine is running."
        )
        failer = getattr(self.matter_ai_summary_repository, "fail_started_pending_older_than", None)
        if not callable(failer):
            return 0
        failed_count = failer(
            business_id=business_id,
            matter_id=matter_id,
            cutoff=cutoff,
            failure_reason=failure_reason,
        )
        if failed_count:
            logger.warning(
                "Failed timed-out Legal matter AI summary run",
                component="LegalMatterService",
                operation="fail_timed_out_started_matter_ai_summary_runs",
                business_id=business_id,
                matter_id=matter_id,
                failed_count=failed_count,
                timeout_seconds=timeout_seconds,
            )
        return int(failed_count or 0)

    def _matter_ai_summary_started_run_timeout_seconds(self) -> int:
        configured = int(getattr(self.settings, "matter_ai_summary_ce_timeout_seconds", 120) or 120)
        return max(120, configured + 60)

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

    def _has_source_delta(self, source_delta: Any) -> bool:
        if not isinstance(source_delta, dict):
            return False
        return self._reviewable_source_delta_count(source_delta) > 0

    def _source_delta_summary(self, source_delta: dict[str, Any]) -> dict[str, Any]:
        summary = source_delta.get("source_delta_summary") if isinstance(source_delta, dict) else None
        return summary if isinstance(summary, dict) else empty_source_delta_summary()

    def _request_court_refresh_summary_generation(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        base_summary: dict[str, Any],
        source_delta: dict[str, Any],
        generated_by: str | None,
    ) -> dict[str, Any]:
        matter_id = matter["matter_id"]
        snapshot_id = self._latest_court_snapshot_id(matter=matter, source_delta=source_delta)
        snapshot = (
            self.snapshot_repository.find_by_id(business_id, snapshot_id, include_expired=True)
            if snapshot_id
            else None
        )
        normalized_payload = self._normalized_payload_from_snapshot(snapshot or {})
        if not snapshot_id or not normalized_payload:
            count = self._reviewable_source_delta_count(source_delta)
            source_count = self._source_delta_count(source_delta)
            status = self._brief_source_status(source_delta)
            self.repository.mark_brief_source_delta(business_id, matter_id, pending_count=count, status=status)
            return {
                "refresh_status": "court_refresh_required",
                "latest_summary_id": base_summary.get("summary_id"),
                "summary_id": None,
                "base_summary_id": base_summary.get("summary_id"),
                "source_delta_count": source_count,
                "source_change_types": self._source_delta_types(source_delta),
                "can_refresh": False,
                "refresh_mode": "court_refresh_required",
                "brief_source_status": status,
                "source_delta_summary": self._source_delta_summary(source_delta),
                "court_signal_count": court_signal_count(source_delta),
                "highest_signal_severity": highest_signal_severity(source_delta),
                "reviewable_source_delta_count": count,
            }
        summary = self.request_matter_ai_summary_generation(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            normalized_payload=normalized_payload,
            generated_by=generated_by,
            generation_mode="court_refresh",
            refresh_reason="court_snapshot_changed",
        )
        if summary:
            summary = (
                self.matter_ai_summary_repository.find_by_id(
                    business_id=business_id,
                    summary_id=summary["summary_id"],
                )
                or summary
            )
        refresh_status = "pending"
        if summary and summary.get("queued_at"):
            refresh_status = "queued"
        elif summary:
            refresh_status = str(summary.get("status") or "pending")
        return {
            "refresh_status": refresh_status,
            "latest_summary_id": base_summary.get("summary_id"),
            "summary_id": (summary or {}).get("summary_id"),
            "base_summary_id": base_summary.get("summary_id"),
            "source_delta_count": self._source_delta_count(source_delta),
            "source_change_types": self._source_delta_types(source_delta),
            "can_refresh": bool(summary),
            "refresh_mode": "court_refresh_required",
            "brief_source_status": self._brief_source_status(source_delta),
            "source_delta_summary": self._source_delta_summary(source_delta),
            "court_signal_count": court_signal_count(source_delta),
            "highest_signal_severity": highest_signal_severity(source_delta),
            "reviewable_source_delta_count": self._reviewable_source_delta_count(source_delta),
        }

    def _request_initial_summary_retry(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        generated_by: str | None,
    ) -> dict[str, Any]:
        matter_id = matter["matter_id"]
        latest_run = self.matter_ai_summary_repository.find_latest(
            business_id=business_id,
            matter_id=matter_id,
            include_stale=False,
        )
        snapshot_id = self._initial_summary_retry_snapshot_id(matter=matter, latest_run=latest_run)
        snapshot = (
            self.snapshot_repository.find_by_id(business_id, snapshot_id, include_expired=True)
            if snapshot_id
            else None
        )
        normalized_payload = self._normalized_payload_from_snapshot(snapshot or {})
        if not snapshot_id or not normalized_payload:
            raise ValueError("No source-backed court snapshot is available to retry matter intelligence")
        if latest_run and latest_run.get("status") not in {"failed", "pending"}:
            raise ValueError("No completed Legal matter AI summary exists to enrich")

        summary = self.request_matter_ai_summary_generation(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            normalized_payload=normalized_payload,
            generated_by=generated_by,
            generation_mode="initial",
            refresh_reason="manual_initial_retry",
        )
        if summary:
            summary = (
                self.matter_ai_summary_repository.find_by_id(
                    business_id=business_id,
                    summary_id=summary["summary_id"],
                )
                or summary
            )
        refresh_status = "pending"
        if summary and summary.get("queued_at"):
            refresh_status = "queued"
        elif summary:
            refresh_status = str(summary.get("status") or "pending")
        return {
            "refresh_status": refresh_status,
            "latest_summary_id": None,
            "summary_id": (summary or latest_run or {}).get("summary_id"),
            "base_summary_id": None,
            "source_delta_count": 1,
            "source_change_types": ["court_snapshot"],
            "can_refresh": bool(summary and refresh_status == "failed"),
            "refresh_mode": "initial_retry_required",
            "brief_source_status": "clean",
            "source_delta_summary": empty_source_delta_summary(),
            "court_signal_count": 0,
            "highest_signal_severity": None,
            "reviewable_source_delta_count": 0,
        }

    def _can_retry_initial_summary(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        latest_run: dict[str, Any] | None,
    ) -> bool:
        if not latest_run or latest_run.get("status") != "failed":
            return False
        snapshot_id = self._initial_summary_retry_snapshot_id(matter=matter, latest_run=latest_run)
        if not snapshot_id:
            return False
        snapshot = self.snapshot_repository.find_by_id(business_id, snapshot_id, include_expired=True)
        return bool(self._normalized_payload_from_snapshot(snapshot or {}))

    def _initial_summary_retry_snapshot_id(
        self,
        *,
        matter: dict[str, Any],
        latest_run: dict[str, Any] | None,
    ) -> str | None:
        if latest_run and latest_run.get("source_snapshot_id"):
            return str(latest_run["source_snapshot_id"])
        return matter.get("last_refresh_snapshot_id") or matter.get("import_snapshot_id")

    def _latest_court_snapshot_id(self, *, matter: dict[str, Any], source_delta: dict[str, Any]) -> str | None:
        for item in source_delta.get("court_snapshot_changes") or []:
            if isinstance(item, dict) and item.get("snapshot_id"):
                return str(item["snapshot_id"])
        return matter.get("last_refresh_snapshot_id") or matter.get("import_snapshot_id")

    def _enrichment_refresh_status(
        self,
        summary: dict[str, Any],
        base_summary: dict[str, Any],
        source_delta: dict[str, Any],
        refresh_status: str,
    ) -> dict[str, Any]:
        return {
            "refresh_status": refresh_status,
            "latest_summary_id": base_summary.get("summary_id"),
            "summary_id": summary.get("summary_id"),
            "base_summary_id": base_summary.get("summary_id"),
            "source_delta_count": self._source_delta_count(source_delta),
            "source_change_types": self._source_delta_types(source_delta),
            "can_refresh": True,
            "refresh_mode": court_refresh_mode_from_delta(source_delta),
            "brief_source_status": self._brief_source_status(source_delta),
            "source_delta_summary": self._source_delta_summary(source_delta),
            "court_signal_count": court_signal_count(source_delta),
            "highest_signal_severity": highest_signal_severity(source_delta),
            "reviewable_source_delta_count": self._reviewable_source_delta_count(source_delta),
        }
