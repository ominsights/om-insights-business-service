"""Legal matter AI extraction run state methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *


class LegalMatterExtractionRunStateMixin:
    """Internal workflow slice mixed into LegalMatterService."""

    def create_ai_extraction_run(
        self,
        *,
        business_id: str,
        matter_id: str,
        tool_slug: str,
        document_ids: list[str],
        idempotency_key: str,
        token_budget: int,
    ) -> dict[str, Any]:
        if not self.extraction_run_repository:
            raise LegalProviderError(
                code="LEGAL_AI_EXTRACTION_REPOSITORY_NOT_CONFIGURED",
                message="Legal AI extraction is not configured",
                provider="legal",
                status_code=503,
            )
        matter_scope = set(self.get_matter_document_scope(business_id, matter_id))
        out_of_scope = [
            document_id
            for document_id in document_ids
            if document_id not in matter_scope
        ]
        if out_of_scope:
            raise LegalProviderError(
                code="LEGAL_AI_DOCUMENT_SCOPE_VIOLATION",
                message="AI extraction can only use documents linked to this matter",
                provider="legal",
                status_code=400,
            )
        logger.info(
            "Legal AI extraction attempted",
            component="LegalMatterService",
            operation="extraction_attempted",
            business_id=business_id,
            matter_id=matter_id,
            tool_slug=tool_slug,
            document_count=len(document_ids),
            token_budget=token_budget,
        )
        run, created = self.extraction_run_repository.create_or_get(
            business_id=business_id,
            matter_id=matter_id,
            tool_slug=tool_slug,
            document_ids=document_ids,
            idempotency_key=idempotency_key,
            token_budget=token_budget,
        )
        return run

    def complete_ai_extraction_run(
        self,
        *,
        business_id: str,
        run_id: str,
        status: str,
        actual_tokens: int | None,
        cost_units: int | None,
        candidates_produced: int,
        candidates_accepted: int,
        candidates_dismissed: int,
        degradation_level: str = "none",
        degraded_reason: str | None = None,
        duration_ms: int | None = None,
    ) -> dict[str, Any] | None:
        if not self.extraction_run_repository:
            return None
        run = self.extraction_run_repository.mark_completed(
            business_id=business_id,
            run_id=run_id,
            status=status,
            actual_tokens=actual_tokens,
            cost_units=cost_units,
            candidates_produced=candidates_produced,
            candidates_accepted=candidates_accepted,
            candidates_dismissed=candidates_dismissed,
            degradation_level=degradation_level,
            degraded_reason=degraded_reason,
        )
        logger.info(
            "Legal AI extraction completed",
            component="LegalMatterService",
            operation="extraction_completed",
            business_id=business_id,
            run_id=run_id,
            candidates_produced=candidates_produced,
            actual_tokens=actual_tokens,
            duration_ms=duration_ms,
        )
        return run

    def log_extraction_validated(
        self,
        *,
        business_id: str,
        run_id: str,
        accepted: int,
        downgraded: int,
        rejected: int,
    ) -> None:
        logger.info(
            "Legal AI extraction validated",
            component="LegalMatterService",
            operation="extraction_validated",
            business_id=business_id,
            run_id=run_id,
            accepted=accepted,
            downgraded=downgraded,
            rejected=rejected,
        )

    def log_extraction_failed(
        self,
        *,
        business_id: str,
        run_id: str,
        error: str,
        degradation_level: str,
    ) -> None:
        logger.warning(
            "Legal AI extraction failed",
            component="LegalMatterService",
            operation="extraction_failed",
            business_id=business_id,
            run_id=run_id,
            error=error,
            degradation_level=degradation_level,
        )

    def _actual_tokens_from_ce_response(
        self, ce_response: dict[str, Any]
    ) -> int | None:
        token_usage = ce_response.get("token_usage") or {}
        if not isinstance(token_usage, dict):
            return None
        try:
            return int(token_usage.get("total") or 0)
        except (TypeError, ValueError):
            return None

    def _latest_replayable_extraction_run(
        self,
        *,
        business_id: str,
        matter_id: str,
        tool_slug: str,
        document_ids: list[str],
        excluded_run_id: str | None,
    ) -> dict[str, Any] | None:
        if not self.extraction_run_repository:
            return None
        latest = self.extraction_run_repository.find_latest_for_scope(
            business_id=business_id,
            matter_id=matter_id,
            tool_slug=tool_slug,
            document_ids=document_ids,
        )
        if not latest or latest.get("run_id") == excluded_run_id:
            return None
        if latest.get("status") in {"pending", "completed", "partial"}:
            return latest
        return None

    def _extraction_run_response(
        self,
        run: dict[str, Any],
        *,
        document_ids: list[str],
        skipped_document_ids: list[str],
    ) -> LegalObligationExtractionRunResponse:
        status = run.get("status") or "pending"
        candidates_produced = int(run.get("candidates_produced") or 0)
        return LegalObligationExtractionRunResponse(
            run_id=run["run_id"],
            status=status,
            message=self._extraction_message(status, candidates_produced),
            document_ids=document_ids,
            candidates_produced=candidates_produced,
            candidates_accepted=int(run.get("candidates_accepted") or 0),
            candidates_dismissed=int(run.get("candidates_dismissed") or 0),
            degradation_level=run.get("degradation_level") or "none",
            degraded_reason=run.get("degraded_reason"),
            skipped_document_ids=skipped_document_ids,
        )

    def _extraction_message(self, status: str, candidates_produced: int) -> str:
        if status == "failed":
            return "Extraction failed. The AI service was temporarily unavailable. Try again later."
        if status == "superseded":
            return "A newer extraction run replaced this result."
        if status == "partial":
            return f"{candidates_produced} possible direction(s) found. Some content could not be fully analyzed."
        if candidates_produced == 0:
            return "No directions found in the analyzed source. Review the original order for completeness."
        return (
            f"{candidates_produced} possible direction(s) found. "
            "Review them against the original order before relying on this for hearing preparation."
        )

    def _supersede_ai_suggested_candidates_from_prior_run(
        self,
        *,
        business_id: str,
        matter_id: str,
        superseded_run_id: str | None,
    ) -> None:
        if not superseded_run_id:
            return
        if not hasattr(self.action_repository, "supersede_ai_suggested_by_run"):
            return
        count = self.action_repository.supersede_ai_suggested_by_run(
            business_id=business_id,
            matter_id=matter_id,
            extraction_run_id=superseded_run_id,
        )
        logger.info(
            "Legal AI prior candidates superseded",
            component="LegalMatterService",
            operation="extraction_superseded_candidates",
            business_id=business_id,
            matter_id=matter_id,
            run_id=superseded_run_id,
            candidates_superseded=count,
        )

    def _mark_prior_extraction_replaced(
        self,
        *,
        business_id: str,
        matter_id: str,
        superseded_run_id: str | None,
    ) -> None:
        if not superseded_run_id:
            return
        if self.extraction_run_repository:
            self.extraction_run_repository.mark_superseded(
                business_id=business_id,
                run_id=superseded_run_id,
            )
        self._supersede_ai_suggested_candidates_from_prior_run(
            business_id=business_id,
            matter_id=matter_id,
            superseded_run_id=superseded_run_id,
        )
