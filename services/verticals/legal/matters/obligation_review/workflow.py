"""Request, queue, and worker orchestration for obligation review."""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

from models.verticals.legal.fingerprints import stable_hash
from services.context_engine.errors import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.verticals.legal.matters.obligation_review.ce_request import build_obligation_review_ce_payload
from services.verticals.legal.matters.obligation_review.constants import (
    OBLIGATION_REVIEW_ACTION,
    OBLIGATION_REVIEW_TOOL,
    OBLIGATION_REVIEW_WORKFLOW_KIND,
)
from services.verticals.legal.matters.obligation_review.packet import (
    LegalMatterObligationPacketBuilder,
    document_ids_for_obligation_sources,
)
from services.verticals.legal.matters.obligation_review.parser import parse_obligation_review_ce_response
from services.verticals.legal.matters.obligation_review.validator import LegalMatterObligationReviewValidator
from services.verticals.legal.matters.support.dependencies import (
    LegalObligationReviewRunResponse,
    PlanCode,
    RequestLegalObligationReviewRunRequest,
)

logger = StructuredLogger.get_logger("business-service.legal.obligation-review")


class LegalMatterObligationReviewWorkflowMixin:
    """Matter-level source-backed obligation review workflow."""

    def obligation_review_rate_idempotency_key(
        self,
        business_id: str,
        matter_id: str,
        payload: RequestLegalObligationReviewRunRequest,
    ) -> str | None:
        if payload.force_rerun:
            return None
        if payload.idempotency_key:
            return payload.idempotency_key
        packet, *_ = self._build_obligation_review_packet_for_matter(business_id=business_id, matter_id=matter_id)
        return self._obligation_review_idempotency_key(matter_id=matter_id, source_packet_hash=packet["packet_hash"])

    def request_obligation_review_run(
        self,
        business_id: str,
        matter_id: str,
        payload: RequestLegalObligationReviewRunRequest,
        *,
        requested_by: str,
        plan_code: PlanCode | str,
    ) -> LegalObligationReviewRunResponse:
        (
            packet,
            manifest,
            _source_delta,
            covered_manifest,
            document_ids,
        ) = self._build_obligation_review_packet_for_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        source_packet_hash = str(packet["packet_hash"])
        source_scope_key = str(packet.get("source_manifest_hash") or stable_hash(manifest))
        idempotency_key = payload.idempotency_key or self._obligation_review_idempotency_key(
            matter_id=matter_id,
            source_packet_hash=source_packet_hash,
        )
        if payload.force_rerun:
            idempotency_key = f"{idempotency_key}:rerun:{self._request_id(business_id, operation='obligation-review')}"
        token_budget = self.derive_token_budget(plan_code, "obligation_extraction")
        run, created = self.extraction_run_repository.create_or_get_matter_source_run(
            business_id=business_id,
            matter_id=matter_id,
            tool_slug=OBLIGATION_REVIEW_TOOL,
            workflow_kind=OBLIGATION_REVIEW_WORKFLOW_KIND,
            source_scope_key=source_scope_key,
            source_packet_hash=source_packet_hash,
            source_manifest=manifest,
            covered_manifest=covered_manifest,
            source_coverage=packet.get("source_coverage") or {},
            document_ids=document_ids,
            idempotency_key=idempotency_key,
            token_budget=token_budget,
            plan_code=plan_code.value if isinstance(plan_code, PlanCode) else str(plan_code),
            requested_by=requested_by,
        )
        if created:
            self._queue_obligation_review_run(run)
            run = (
                self.extraction_run_repository.find_by_id(business_id=business_id, run_id=run["run_id"])
                or run
            )
        return self._obligation_review_run_response(run)

    def get_obligation_review_status(self, *, business_id: str, matter_id: str) -> LegalObligationReviewRunResponse:
        run = self.extraction_run_repository.find_latest_for_workflow(
            business_id=business_id,
            matter_id=matter_id,
            workflow_kind=OBLIGATION_REVIEW_WORKFLOW_KIND,
        )
        if not run:
            return LegalObligationReviewRunResponse(
                run_id="none",
                status="skipped",
                message="No obligation review has been requested yet.",
                can_review_sources=True,
                notice={
                    "level": "info",
                    "message": "Review matter sources when you want source-linked obligation candidates.",
                },
            )
        return self._obligation_review_run_response(run)

    def process_legal_obligation_review_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        if message.get("action") != OBLIGATION_REVIEW_ACTION:
            raise ValueError("Unsupported Legal obligation review worker action")
        business_id = str(message.get("business_id") or "").strip()
        matter_id = str(message.get("matter_id") or "").strip()
        run_id = str(message.get("run_id") or "").strip()
        if not business_id or not matter_id or not run_id:
            raise ValueError("Obligation review message is missing required identifiers")
        run = self.extraction_run_repository.find_by_id(business_id=business_id, run_id=run_id)
        if not run:
            raise ValueError("Legal obligation review run was not found")
        if run.get("status") in {"completed", "partial", "failed", "superseded"}:
            return run
        stored_matter_id = str(run.get("matter_id") or "").strip()
        if stored_matter_id and stored_matter_id != matter_id:
            return self.extraction_run_repository.mark_failed(
                business_id=business_id,
                run_id=run_id,
                degraded_reason="The review job no longer matches this matter. Start a fresh source review.",
                degradation_level="full",
            )
        message_idempotency_key = str(message.get("idempotency_key") or "").strip()
        stored_idempotency_key = str(run.get("idempotency_key") or "").strip()
        if message_idempotency_key and stored_idempotency_key and message_idempotency_key != stored_idempotency_key:
            return self.extraction_run_repository.mark_failed(
                business_id=business_id,
                run_id=run_id,
                degraded_reason="The review job no longer matches this request. Start a fresh source review.",
                degradation_level="full",
            )
        message_packet_hash = str(message.get("source_packet_hash") or "").strip()
        if message_packet_hash and message_packet_hash != str(run.get("source_packet_hash") or ""):
            return self.extraction_run_repository.mark_failed(
                business_id=business_id,
                run_id=run_id,
                degraded_reason="Matter sources changed before obligation review ran. Start a fresh review.",
                degradation_level="partial",
            )
        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            return self.extraction_run_repository.mark_failed(
                business_id=business_id,
                run_id=run_id,
                degraded_reason="Legal matter not found",
            )
        (
            packet,
            _manifest,
            _source_delta,
            _covered_manifest,
            document_ids,
        ) = self._build_obligation_review_packet_for_matter(
            business_id=business_id,
            matter_id=matter_id,
            matter=matter,
        )
        if packet.get("packet_hash") != run.get("source_packet_hash"):
            return self.extraction_run_repository.mark_failed(
                business_id=business_id,
                run_id=run_id,
                degraded_reason="Matter sources changed before obligation review ran. Start a fresh review.",
                degradation_level="partial",
            )
        started_run = self.extraction_run_repository.mark_started(business_id=business_id, run_id=run_id)
        if not started_run:
            return self.extraction_run_repository.find_by_id(business_id=business_id, run_id=run_id) or run
        run = started_run
        ce_payload = build_obligation_review_ce_payload(
            service=self,
            business_id=business_id,
            matter=matter,
            run=run,
            matter_obligation_packet=packet,
            document_ids=document_ids,
        )
        try:
            ce_response = self.context_engine_adapter.extract_structured(ce_payload, request_id=run_id)
        except ContextEngineTimeoutError as exc:
            self._log_obligation_review_ce_failure(
                business_id=business_id,
                matter_id=matter_id,
                run_id=run_id,
                exc=exc,
            )
            return self.extraction_run_repository.mark_failed(
                business_id=business_id,
                run_id=run_id,
                degraded_reason="Source review timed out before completion. Try again after checking matter sources.",
            )
        except (ContextEngineUnavailableError, ContextEngineAdapterError) as exc:
            self._log_obligation_review_ce_failure(
                business_id=business_id,
                matter_id=matter_id,
                run_id=run_id,
                exc=exc,
            )
            return self.extraction_run_repository.mark_failed(
                business_id=business_id,
                run_id=run_id,
                degraded_reason="Source review service is unavailable. Try again in a few minutes.",
            )
        parsed = parse_obligation_review_ce_response(ce_response)
        if parsed.get("status") == "failed":
            return self.extraction_run_repository.mark_failed(
                business_id=business_id,
                run_id=run_id,
                degraded_reason=parsed.get("degraded_reason") or "Source review failed",
            )
        current_packet, *_ = self._build_obligation_review_packet_for_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        if current_packet.get("packet_hash") != run.get("source_packet_hash"):
            return self.extraction_run_repository.mark_failed(
                business_id=business_id,
                run_id=run_id,
                degraded_reason="Matter sources changed while obligation review was running. Start a fresh review.",
                degradation_level="partial",
            )
        candidates = [item for item in parsed.get("candidates") or [] if isinstance(item, dict)]
        documents = self.document_repository.find_by_ids(business_id, document_ids) if document_ids else []
        documents_by_id = {
            str(doc.get("document_id") or doc.get("id") or ""): doc
            for doc in documents
            if doc.get("document_id") or doc.get("id")
        }
        validator = LegalMatterObligationReviewValidator()
        accepted: list[dict[str, Any]] = []
        downgraded = rejected = 0
        for candidate in candidates:
            normalized, _reason, was_downgraded = validator.normalize_and_validate(
                candidate,
                matter=matter,
                allowed_refs=packet.get("allowed_source_refs") or [],
                documents_by_id=documents_by_id,
                run_id=run_id,
                source_packet_hash=str(packet.get("packet_hash") or ""),
                model_name=ce_response.get("model_name"),
            )
            if not normalized:
                rejected += 1
                continue
            if was_downgraded:
                downgraded += 1
            accepted.append(normalized)
        upsert_result = self.action_repository.upsert_ai_review_candidates(
            business_id=business_id,
            matter_id=matter_id,
            actions=accepted,
            extraction_run_id=run_id,
        )
        self._supersede_ai_suggested_candidates_from_prior_run(
            business_id=business_id,
            matter_id=matter_id,
            superseded_run_id=run.get("supersedes_run_id"),
        )
        if run.get("supersedes_run_id") and self.extraction_run_repository:
            self.extraction_run_repository.mark_superseded(
                business_id=business_id,
                run_id=run["supersedes_run_id"],
            )
        status = (
            "partial"
            if parsed.get("status") == "partial" or parsed.get("degradation_level") == "partial"
            else "completed"
        )
        return self.extraction_run_repository.mark_obligation_review_completed(
            business_id=business_id,
            run_id=run_id,
            status=status,
            actual_tokens=self._actual_tokens_from_ce_response(ce_response),
            candidates_produced=len(candidates),
            candidates_created=upsert_result.get("created_count", 0),
            candidates_updated=upsert_result.get("updated_count", 0),
            candidates_linked_to_existing=upsert_result.get("linked_to_existing_count", 0),
            candidates_downgraded=downgraded,
            candidates_rejected=rejected,
            degradation_level=parsed.get("degradation_level") or ("partial" if status == "partial" else "none"),
            degraded_reason=parsed.get("degraded_reason"),
        )

    def _build_obligation_review_packet_for_matter(
        self,
        *,
        business_id: str,
        matter_id: str,
        matter: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], list[str]]:
        matter = matter or self._get_matter_or_raise(business_id, matter_id)
        self._reconcile_matter_sources(business_id=business_id, matter=matter)
        matter = self.repository.find_by_id(business_id, matter_id) or matter
        ledger_entries = (
            self.matter_source_ledger_repository.list_for_matter(
                business_id=business_id,
                matter_id=matter_id,
            )
            if self.matter_source_ledger_repository
            else []
        )
        timeline_events = self.timeline_repository.list_by_matter(business_id=business_id, matter_id=matter_id)
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
            include_dismissed=True,
            limit=None,
        )
        document_ids = list(
            dict.fromkeys(
                [
                    *document_ids_for_obligation_sources(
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
        latest_summary = (
            self.matter_ai_summary_repository.find_latest_completed(
                business_id=business_id,
                matter_id=matter_id,
            )
            if self.matter_ai_summary_repository
            else None
        )
        builder = LegalMatterObligationPacketBuilder(
            max_chars=getattr(self.settings, "obligation_review_source_packet_max_chars", 50000),
            reference_context_builder=self._build_source_packet_reference_context,
        )
        packet, manifest, source_delta, covered_manifest = builder.build(
            matter=matter,
            ledger_entries=ledger_entries,
            documents=documents,
            timeline_events=timeline_events,
            obligations=obligations,
            latest_summary=latest_summary,
        )
        return packet, manifest, source_delta, covered_manifest, document_ids[:80]

    def _obligation_review_idempotency_key(self, *, matter_id: str, source_packet_hash: str) -> str:
        return f"{OBLIGATION_REVIEW_WORKFLOW_KIND}:{matter_id}:{source_packet_hash}"

    def _obligation_review_run_response(self, run: dict[str, Any]) -> LegalObligationReviewRunResponse:
        status = str(run.get("status") or "pending")
        if status not in {"pending", "queued", "started", "completed", "partial", "failed", "superseded", "skipped"}:
            status = "pending"
        notice = self._obligation_review_notice(status, run)
        return LegalObligationReviewRunResponse(
            run_id=str(run.get("run_id") or "none"),
            status=status,
            message=notice.get("message") if notice else None,
            workflow_kind=str(run.get("workflow_kind") or OBLIGATION_REVIEW_WORKFLOW_KIND),
            source_packet_hash=run.get("source_packet_hash"),
            source_scope_key=run.get("source_scope_key"),
            source_coverage=run.get("source_coverage") or {},
            candidates_produced=int(run.get("candidates_produced") or 0),
            candidates_created=int(run.get("candidates_created") or 0),
            candidates_updated=int(run.get("candidates_updated") or 0),
            candidates_linked_to_existing=int(run.get("candidates_linked_to_existing") or 0),
            candidates_downgraded=int(run.get("candidates_downgraded") or 0),
            candidates_rejected=int(run.get("candidates_rejected") or 0),
            degradation_level=run.get("degradation_level") or "none",
            degraded_reason=run.get("degraded_reason"),
            queued_at=run.get("queued_at"),
            started_at=run.get("started_at"),
            completed_at=run.get("completed_at"),
            can_review_sources=status not in {"queued", "started", "pending"},
            notice=notice,
        )

    def _obligation_review_notice(self, status: str, run: dict[str, Any]) -> dict[str, Any]:
        if status in {"pending", "queued"}:
            return {"level": "info", "message": "Obligation review queued."}
        if status == "started":
            return {"level": "info", "message": "Reviewing matter sources."}
        if status == "failed":
            return {
                "level": "warning",
                "message": run.get("degraded_reason") or "Could not complete obligation review.",
            }
        if status == "partial":
            return {"level": "warning", "message": "Review complete for available sources."}
        if status == "completed":
            return {"level": "success", "message": "Obligation review complete."}
        return {"level": "info", "message": "Review matter sources when needed."}

    def _log_obligation_review_ce_failure(
        self,
        *,
        business_id: str,
        matter_id: str,
        run_id: str,
        exc: Exception,
    ) -> None:
        logger.warning(
            "Legal obligation review CE call failed",
            component="LegalMatterService",
            operation="process_legal_obligation_review_message",
            business_id=business_id,
            matter_id=matter_id,
            run_id=run_id,
            error_type=exc.__class__.__name__,
        )
