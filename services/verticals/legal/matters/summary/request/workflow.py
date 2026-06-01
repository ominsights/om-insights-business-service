"""Request-side orchestration for Legal matter intelligence briefs.

This file owns durable request intent only. Initial import may queue the first
brief automatically because it creates first value. Every later brief refresh is
explicitly lawyer-triggered from the UI. Helper policies for source packets,
refresh status, and research recommendations live in sibling modules so this file
stays readable.
"""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

from models.verticals.legal.fingerprints import matter_intelligence_summary_input_hash, stable_hash
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract
from services.verticals.legal.matters.summary.request.initial_retry import LegalMatterAISummaryInitialRetryMixin
from services.verticals.legal.matters.summary.request.refresh_status import LegalMatterAISummaryRefreshStatusMixin
from services.verticals.legal.matters.summary.request.research_recommendation import (
    LegalMatterAISummaryResearchRecommendationMixin,
)
from services.verticals.legal.matters.summary.request.run_repair import LegalMatterAISummaryRunRepairMixin
from services.verticals.legal.matters.summary.request.source_packet_context import (
    LegalMatterAISummarySourcePacketContextMixin,
)
from services.verticals.legal.matters.summary.source_hash import matter_summary_source_hash

logger = StructuredLogger.get_logger("business-service")


class LegalMatterAISummaryRequestWorkflowMixin(
    LegalMatterAISummaryRunRepairMixin,
    LegalMatterAISummaryInitialRetryMixin,
    LegalMatterAISummaryRefreshStatusMixin,
    LegalMatterAISummaryResearchRecommendationMixin,
    LegalMatterAISummarySourcePacketContextMixin,
    LegalMatterAISummaryHostContract,
):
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
        court_source_hash = self.matter_ai_summary_repository.summary_source_hash_for_payload(normalized_payload)
        summary_source_hash = matter_summary_source_hash(
            summary_repository=self.matter_ai_summary_repository,
            normalized_payload=normalized_payload,
            matter=matter,
        )
        summary_input_hash = matter_intelligence_summary_input_hash(
            generation_mode="initial",
            research_policy="bounded_research",
            source_snapshot_id=snapshot_id,
            source_hash=summary_source_hash,
        )
        source_manifest = self._initial_source_manifest(
            snapshot_id=snapshot_id,
            source_hash=court_source_hash,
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
                source_hash=court_source_hash,
                change_relevant_hash=court_source_hash,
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
            except_source_hash=summary_source_hash,
        )
        summary, created = self.matter_ai_summary_repository.create_or_get_pending(
            business_id=business_id,
            matter_id=matter_id,
            source_snapshot_id=snapshot_id,
            summary_source_hash=summary_source_hash,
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

        source_delta_fingerprint = str(source_delta.get("delta_hash") or stable_hash(full_manifest))
        summary_source_hash = self._delta_refresh_summary_source_hash(
            full_manifest=full_manifest,
            source_delta_fingerprint=source_delta_fingerprint,
            base_summary_id=base_summary.get("summary_id"),
        )
        summary_input_hash = matter_intelligence_summary_input_hash(
            generation_mode="delta_aware_refresh",
            research_policy=research_policy,
            source_delta_fingerprint=source_delta_fingerprint,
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
            refresh_status="no_new_sources" if count == 0 else self._brief_source_status(source_delta),
            latest_summary=latest,
            summary=None,
            source_delta=source_delta,
            can_refresh=count > 0,
            refresh_mode="delta_aware_refresh" if count > 0 else "no_new_sources",
            brief_source_status=self._brief_source_status(source_delta),
            research_policy=None,
            research_recommendation=recommendation,
        )

    def _latest_court_snapshot_id(self, *, matter: dict[str, Any], source_delta: dict[str, Any]) -> str | None:
        for item in source_delta.get("court_snapshot_changes") or []:
            if isinstance(item, dict) and item.get("snapshot_id"):
                return str(item["snapshot_id"])
        return matter.get("last_refresh_snapshot_id") or matter.get("import_snapshot_id")
