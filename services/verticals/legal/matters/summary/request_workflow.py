"""Request-side orchestration for Legal matter intelligence briefs.

This file owns durable intent, not AI writing. Initial import may queue the
first brief automatically because it creates first value. Every later brief
refresh is explicitly lawyer-triggered from the UI. Court refreshes and source
ledger reconciliation only mark the brief as potentially stale.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from shared_layer.logging import StructuredLogger

from models.verticals.legal.fingerprints import matter_intelligence_summary_input_hash, stable_hash
from services.verticals.legal.matters.source_context.collector import MatterSourceCollector
from services.verticals.legal.matters.source_context.court_signal_summary import (
    court_signal_count,
    highest_signal_severity,
)
from services.verticals.legal.matters.source_context.models import (
    REFRESH_RELEVANT_CHANGE_CLASSES,
    empty_source_delta_summary,
)
from services.verticals.legal.matters.source_context.packet_builder import MatterSourcePacketBuilder
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract

logger = StructuredLogger.get_logger("business-service")


class LegalMatterAISummaryRequestWorkflowMixin(LegalMatterAISummaryHostContract):
    """Create or reuse durable summary runs before asynchronous processing."""

    def request_matter_ai_summary_generation(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        normalized_payload: dict[str, Any],
        generated_by: str | None,
        generation_mode: str = "initial",
        refresh_reason: str = "initial_import",
    ) -> dict[str, Any] | None:
        """Queue the first source-backed matter intelligence brief.

        Import confirmation is allowed to request the initial brief because the
        lawyer just created the matter and expects first value. This path is not
        reused for court refreshes; post-import updates go through
        `request_matter_intelligence_brief_refresh`.
        """

        if not self.matter_ai_summary_repository:
            logger.warning(
                "Legal matter AI summary repository is not configured",
                component="LegalMatterService",
                operation="request_matter_ai_summary_generation",
                business_id=business_id,
                matter_id=matter_id,
                snapshot_id=snapshot_id,
            )
            return None

        if generation_mode != "initial":
            raise ValueError("Initial summary generation is the only automatic Legal intelligence path")

        matter = self.repository.find_by_id(business_id, matter_id)
        source_hash = self.matter_ai_summary_repository.summary_source_hash_for_payload(normalized_payload)
        summary_input_hash = matter_intelligence_summary_input_hash(
            generation_mode="initial",
            research_policy="bounded_research",
            source_snapshot_id=snapshot_id,
            source_hash=source_hash,
        )
        source_manifest = self._initial_source_manifest(
            snapshot_id=snapshot_id,
            source_hash=source_hash,
            matter=matter,
            title="Court source snapshot",
            court_source_metadata={"refresh_reason": refresh_reason},
        )
        if self.matter_source_ledger_repository:
            self.matter_source_ledger_repository.upsert_entry(
                business_id=business_id,
                matter_id=matter_id,
                source_type="court_snapshot",
                source_id=snapshot_id,
                source_hash=source_hash,
                change_relevant_hash=source_hash,
                fingerprint_version=self._legal_brief_source_fingerprint_version(),
                title="Court source snapshot",
                metadata={"refresh_reason": refresh_reason},
            )
        self.matter_ai_summary_repository.supersede_pending_for_matter_except_hash(
            business_id=business_id,
            matter_id=matter_id,
            summary_input_hash=summary_input_hash,
        )
        self.matter_ai_summary_repository.mark_stale_for_matter(
            business_id=business_id,
            matter_id=matter_id,
            except_source_hash=source_hash,
        )
        summary, created = self.matter_ai_summary_repository.create_or_get_pending(
            business_id=business_id,
            matter_id=matter_id,
            source_snapshot_id=snapshot_id,
            summary_source_hash=source_hash,
            generated_by=generated_by,
            generation_mode="initial",
            research_policy="bounded_research",
            summary_input_hash=summary_input_hash,
            source_manifest=source_manifest,
            refresh_reason=refresh_reason,
        )
        if not created and summary.get("status") in {"completed", "stale"}:
            return summary
        if not created and summary.get("status") == "pending" and summary.get("queued_at"):
            return summary
        self._queue_matter_ai_summary_generation(summary)
        return summary

    def request_matter_intelligence_brief_refresh(
        self,
        *,
        business_id: str,
        matter_id: str,
        generated_by: str | None,
        include_research: bool = False,
    ) -> dict[str, Any]:
        """Queue a lawyer-triggered complete brief refresh.

        The refresh is delta-aware: CE receives the previous summary and the
        source delta, but it returns a complete updated brief. BS does not ask
        CE for patch operations and does not auto-run this path from court sync.
        """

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

        source_packet, full_manifest, source_delta, covered_manifest = self._build_matter_source_context(
            business_id=business_id,
            matter=matter,
            base_summary=base_summary,
        )
        recommendation = self._research_recommendation(
            base_summary=base_summary,
            source_delta=source_delta,
            full_manifest=full_manifest,
        )
        has_delta = self._has_source_delta(source_delta)
        research_policy = "refresh_research" if include_research else "reuse_existing"
        if not has_delta and not (include_research and recommendation.get("show_option")):
            status = self._brief_source_status(source_delta)
            self.repository.mark_brief_source_delta(business_id, matter_id, pending_count=0, status=status)
            return self._refresh_status_payload(
                refresh_status="no_new_sources",
                latest_summary=base_summary,
                summary=None,
                source_delta=source_delta,
                can_refresh=False,
                refresh_mode="no_new_sources",
                brief_source_status=status,
                research_policy=None,
                research_recommendation=recommendation,
            )

        source_delta_hash = str(source_delta.get("delta_hash") or stable_hash(full_manifest))
        summary_source_hash = self._delta_refresh_summary_source_hash(
            full_manifest=full_manifest,
            source_delta_hash=source_delta_hash,
            base_summary_id=base_summary.get("summary_id"),
        )
        summary_input_hash = matter_intelligence_summary_input_hash(
            generation_mode="delta_aware_refresh",
            research_policy=research_policy,
            source_delta_hash=source_delta_hash,
            base_summary_id=str(base_summary["summary_id"]),
        )
        self.matter_ai_summary_repository.supersede_pending_for_matter_except_hash(
            business_id=business_id,
            matter_id=matter_id,
            summary_input_hash=summary_input_hash,
        )
        summary, created = self.matter_ai_summary_repository.create_or_get_pending(
            business_id=business_id,
            matter_id=matter_id,
            source_snapshot_id=self._latest_court_snapshot_id(matter=matter, source_delta=source_delta),
            summary_source_hash=summary_source_hash,
            generated_by=generated_by,
            generation_mode="delta_aware_refresh",
            research_policy=research_policy,
            summary_input_hash=summary_input_hash,
            base_summary_id=base_summary["summary_id"],
            source_manifest=covered_manifest,
            refresh_reason="manual_research_refresh" if research_policy == "refresh_research" else "manual_refresh",
        )
        self.repository.mark_brief_source_delta(
            business_id,
            matter_id,
            pending_count=self._reviewable_source_delta_count(source_delta),
            status=self._brief_source_status(source_delta),
        )
        if not created and summary.get("status") == "completed":
            return self._refresh_status_payload(
                refresh_status="completed",
                latest_summary=base_summary,
                summary=summary,
                source_delta=source_delta,
                can_refresh=True,
                refresh_mode="delta_aware_refresh",
                brief_source_status=self._brief_source_status(source_delta),
                research_policy=research_policy,
                research_recommendation=recommendation,
            )
        if not created and summary.get("status") == "pending" and summary.get("queued_at"):
            return self._refresh_status_payload(
                refresh_status="pending",
                latest_summary=base_summary,
                summary=summary,
                source_delta=source_delta,
                can_refresh=True,
                refresh_mode="delta_aware_refresh",
                brief_source_status=self._brief_source_status(source_delta),
                research_policy=research_policy,
                research_recommendation=recommendation,
            )

        self._queue_matter_ai_summary_generation(summary)
        dispatched = (
            self.matter_ai_summary_repository.find_by_id(
                business_id=business_id,
                summary_id=summary["summary_id"],
            )
            or summary
        )
        refresh_status = "queued" if dispatched.get("queued_at") else str(dispatched.get("status") or "pending")
        return self._refresh_status_payload(
            refresh_status=refresh_status,
            latest_summary=base_summary,
            summary=dispatched,
            source_delta=source_delta,
            can_refresh=True,
            refresh_mode="delta_aware_refresh",
            brief_source_status=self._brief_source_status(source_delta),
            research_policy=research_policy,
            research_recommendation=recommendation,
        )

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
                return self._empty_refresh_status(
                    refresh_status="failed",
                    summary_id=(latest_run or {}).get("summary_id"),
                    can_refresh=True,
                    refresh_mode="initial_retry_required",
                    source_delta_count=1,
                    source_change_types=["court_snapshot"],
                )
            return self._empty_refresh_status(refresh_status="no_new_sources")

        _source_packet, full_manifest, source_delta, _covered_manifest = self._build_matter_source_context(
            business_id=business_id,
            matter=matter,
            base_summary=latest,
        )
        count = self._reviewable_source_delta_count(source_delta)
        recommendation = self._research_recommendation(
            base_summary=latest,
            source_delta=source_delta,
            full_manifest=full_manifest,
        )
        return self._refresh_status_payload(
            refresh_status="no_new_sources" if count == 0 else "pending",
            latest_summary=latest,
            summary=None,
            source_delta=source_delta,
            can_refresh=count > 0,
            refresh_mode="delta_aware_refresh" if count > 0 else "no_new_sources",
            brief_source_status=self._brief_source_status(source_delta),
            research_policy=None,
            research_recommendation=recommendation,
        )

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
        return {
            "matter_source_packet": packet,
            "source_delta": source_delta,
            "source_delta_summary": self._source_delta_summary(source_delta),
            "source_manifest": full_manifest,
            "covered_manifest": covered_manifest,
            "trust_states": packet.get("trust_states") if isinstance(packet, dict) else {},
            "reference_context": packet.get("reference_context") if isinstance(packet, dict) else {},
        }, full_manifest, covered_manifest

    def _has_source_delta(self, source_delta: Any) -> bool:
        if not isinstance(source_delta, dict):
            return False
        return self._reviewable_source_delta_count(source_delta) > 0

    def _source_delta_summary(self, source_delta: dict[str, Any]) -> dict[str, Any]:
        summary = source_delta.get("source_delta_summary") if isinstance(source_delta, dict) else None
        return summary if isinstance(summary, dict) else empty_source_delta_summary()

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
            raise ValueError("No completed Legal matter intelligence brief exists to refresh")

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
        return self._empty_refresh_status(
            refresh_status=refresh_status,
            summary_id=(summary or latest_run or {}).get("summary_id"),
            can_refresh=bool(summary and refresh_status == "failed"),
            refresh_mode="initial_retry_required",
            generation_mode="initial",
            research_policy="bounded_research",
            source_delta_count=1,
            source_change_types=["court_snapshot"],
        )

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

    def _research_recommendation(
        self,
        *,
        base_summary: dict[str, Any],
        source_delta: dict[str, Any],
        full_manifest: dict[str, Any],
    ) -> dict[str, Any]:
        """Recommend optional legal research without deciding it in Angular.

        This is intentionally heuristic and conservative. It is a suggestion
        surface, not an automatic CE tool policy. Real usage should harden these
        thresholds by observing false positives and stale-brief complaints.
        """

        reason_codes: list[str] = []
        research_results = base_summary.get("research_results")
        research_manifest = base_summary.get("research_manifest")
        if not isinstance(research_results, dict) or not research_results:
            reason_codes.append("previous_brief_has_no_research")
        if not isinstance(research_manifest, dict) or not research_manifest:
            reason_codes.append("previous_research_manifest_missing")

        document_delta_count = len(source_delta.get("documents") or [])
        note_delta_count = len(source_delta.get("lawyer_notes") or [])
        hearing_outcome_count = len(source_delta.get("hearing_outcomes") or [])
        signal_count = court_signal_count(source_delta)
        if document_delta_count >= 2:
            reason_codes.append("multiple_documents_changed")
        if note_delta_count >= 3:
            reason_codes.append("substantial_notes_changed")
        if hearing_outcome_count >= 2:
            reason_codes.append("multiple_hearing_outcomes_logged")
        if signal_count >= 2:
            reason_codes.append("multiple_court_signals")
        if self._source_delta_has_change_class(source_delta, "source_removed"):
            reason_codes.append("checked_material_removed")
        if self._delta_has_research_hint(source_delta):
            reason_codes.append("court_signal_suggests_research")

        if not reason_codes:
            return self._empty_research_recommendation()
        strong_codes = {
            "previous_brief_has_no_research",
            "checked_material_removed",
            "court_signal_suggests_research",
            "multiple_court_signals",
        }
        strength = "strong" if any(code in strong_codes for code in reason_codes) else "suggest"
        return {
            "show_option": True,
            "strength": strength,
            "reason_codes": reason_codes,
            "headline": (
                "Refresh with legal research is recommended."
                if strength == "strong"
                else "Refresh with legal research may help."
            ),
            "last_researched_at": base_summary.get("completed_at"),
            "source_counts": {
                "documents": len(full_manifest.get("documents") or []),
                "notes": len(full_manifest.get("notes") or []),
                "hearing_outcomes": len(full_manifest.get("hearing_outcomes") or []),
            },
        }

    def _empty_research_recommendation(self) -> dict[str, Any]:
        return {
            "show_option": False,
            "strength": "none",
            "reason_codes": [],
            "headline": None,
            "last_researched_at": None,
        }

    def _delta_has_research_hint(self, source_delta: dict[str, Any]) -> bool:
        for change in source_delta.get("court_snapshot_changes") or []:
            if not isinstance(change, dict):
                continue
            for signal in change.get("change_signals") or []:
                if isinstance(signal, dict) and signal.get("suggested_research_query"):
                    return True
        return False

    def _brief_source_status(self, source_delta: dict[str, Any]) -> str:
        if self._reviewable_source_delta_count(source_delta) > 0:
            return "refresh_required" if court_signal_count(source_delta) else "refresh_available"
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
            for key in ("documents", "lawyer_notes", "hearing_outcomes", "court_snapshot_changes", "removed_sources")
        )

    def _source_delta_types(self, source_delta: dict[str, Any]) -> list[str]:
        types = []
        if source_delta.get("documents"):
            types.append("uploaded_document")
        if source_delta.get("lawyer_notes"):
            types.append("lawyer_note")
        if source_delta.get("hearing_outcomes"):
            types.append("hearing_outcome")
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
        keys = ["documents", "lawyer_notes", "hearing_outcomes", "removed_sources"]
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
        source_delta_hash: str | None,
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
                "source_delta_hash": source_delta_hash,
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
        }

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
        note_source = MatterSourceCollector().fingerprints.note_fingerprint(matter=matter or {})
        if note_source:
            note_items.append(self._manifest_item_from_source(note_source))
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
