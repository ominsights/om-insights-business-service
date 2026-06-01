"""Legal matter obligation extraction orchestration methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *


class LegalMatterExtractionOrchestrationMixin:
    """Internal workflow slice mixed into LegalMatterService."""

    def obligation_extraction_rate_idempotency_key(
        self,
        business_id: str,
        matter_id: str,
        payload: ExtractLegalObligationsRequest,
    ) -> str | None:
        """Return the stable extraction intent key used for route-level billing checks.

        Routes need to rate-check before starting CE work, but replayed
        extraction requests must not burn another rate-limit slot. This helper
        performs the same cheap preflight as extraction and returns the canonical
        idempotency key for non-force requests. Force reruns intentionally do not
        dedupe because each click asks for a fresh AI attempt.
        """

        _matter, ready_document_ids, _skipped_document_ids = self._obligation_extraction_preflight(
            business_id=business_id,
            matter_id=matter_id,
            payload=payload,
        )
        if payload.force_rerun:
            return None
        if payload.idempotency_key:
            return str(payload.idempotency_key)
        scope_key = self.extraction_run_repository.document_scope_key(ready_document_ids)
        idempotency_key = f"legal_order_obligation_extraction:{matter_id}:{scope_key}"
        existing = self.extraction_run_repository.find_by_idempotency_key(business_id, idempotency_key)
        if existing and existing.get("status") in {"failed", "superseded"}:
            replay = self._latest_replayable_extraction_run(
                business_id=business_id,
                matter_id=matter_id,
                tool_slug="legal_order_obligation_extraction",
                document_ids=ready_document_ids,
                excluded_run_id=existing.get("run_id"),
            )
            if not replay:
                return None
        return idempotency_key

    def extract_obligations_from_orders(
        self,
        business_id: str,
        matter_id: str,
        payload: ExtractLegalObligationsRequest,
        *,
        requested_by: str,
        plan_code: PlanCode | str,
    ) -> LegalObligationExtractionRunResponse:
        started_at = perf_counter()
        matter, ready_document_ids, skipped_document_ids = self._obligation_extraction_preflight(
            business_id=business_id,
            matter_id=matter_id,
            payload=payload,
        )

        tool_slug = "legal_order_obligation_extraction"
        scope_key = self.extraction_run_repository.document_scope_key(ready_document_ids)
        idempotency_key = payload.idempotency_key or f"{tool_slug}:{matter_id}:{scope_key}"
        if payload.force_rerun:
            idempotency_key = f"{idempotency_key}:rerun:{uuid4()}"
        token_budget = self.derive_token_budget(plan_code, "obligation_extraction")
        run, created = self.extraction_run_repository.create_or_get(
            business_id=business_id,
            matter_id=matter_id,
            tool_slug=tool_slug,
            document_ids=ready_document_ids,
            idempotency_key=idempotency_key,
            token_budget=token_budget,
        )
        if not created:
            if not payload.idempotency_key and run.get("status") in {
                "failed",
                "superseded",
            }:
                replay = self._latest_replayable_extraction_run(
                    business_id=business_id,
                    matter_id=matter_id,
                    tool_slug=tool_slug,
                    document_ids=ready_document_ids,
                    excluded_run_id=run.get("run_id"),
                )
                if replay:
                    return self._extraction_run_response(
                        replay,
                        document_ids=ready_document_ids,
                        skipped_document_ids=skipped_document_ids,
                    )
                retry_key = f"{idempotency_key}:retry:{uuid4()}"
                run, created = self.extraction_run_repository.create_or_get(
                    business_id=business_id,
                    matter_id=matter_id,
                    tool_slug=tool_slug,
                    document_ids=ready_document_ids,
                    idempotency_key=retry_key,
                    token_budget=token_budget,
                )
            else:
                return self._extraction_run_response(
                    run,
                    document_ids=ready_document_ids,
                    skipped_document_ids=skipped_document_ids,
                )
        if not created:
            return self._extraction_run_response(
                run,
                document_ids=ready_document_ids,
                skipped_document_ids=skipped_document_ids,
            )
        ce_payload = {
            "business_id": business_id,
            "user_id": requested_by,
            "domain": "legal",
            "tier": self._ce_tier_for_plan(plan_code),
            "document_ids": ready_document_ids,
            "project_id": (matter.get("linked_project_id") or None),
            "query": self._build_extraction_query(
                matter=matter,
                business_id=business_id,
                document_ids=ready_document_ids,
            ),
            "response_mode": "raw_json",
            "token_budget": token_budget,
            "active_tools": ["legal_order_obligation_extraction"],
            "request_id": run["run_id"],
            "metadata": {
                "operation": "structured_extraction",
                "vertical": "legal",
                "matter_id": matter_id,
            },
        }
        try:
            ce_response = self.context_engine_adapter.extract_structured(
                ce_payload,
                request_id=run["run_id"],
            )
        except (
            ContextEngineTimeoutError,
            ContextEngineUnavailableError,
            ContextEngineAdapterError,
        ) as exc:
            completed = (
                self.complete_ai_extraction_run(
                    business_id=business_id,
                    run_id=run["run_id"],
                    status="failed",
                    actual_tokens=None,
                    cost_units=None,
                    candidates_produced=0,
                    candidates_accepted=0,
                    candidates_dismissed=0,
                    degradation_level="full",
                    degraded_reason=str(exc),
                    duration_ms=int((perf_counter() - started_at) * 1000),
                )
                or run
            )
            self.log_extraction_failed(
                business_id=business_id,
                run_id=run["run_id"],
                error=completed.get("degraded_reason") or str(exc),
                degradation_level="full",
            )
            return self._extraction_run_response(
                completed,
                document_ids=ready_document_ids,
                skipped_document_ids=skipped_document_ids,
            )

        # Parse the generic CE response — extract the LLM's structured output
        extraction_data = self._parse_ce_extraction_response(ce_response)
        if extraction_data.get("status") == "failed":
            completed = (
                self.complete_ai_extraction_run(
                    business_id=business_id,
                    run_id=run["run_id"],
                    status="failed",
                    actual_tokens=self._actual_tokens_from_ce_response(ce_response),
                    cost_units=None,
                    candidates_produced=0,
                    candidates_accepted=0,
                    candidates_dismissed=0,
                    degradation_level="full",
                    degraded_reason=extraction_data.get("degraded_reason") or "Structured extraction failed",
                    duration_ms=int((perf_counter() - started_at) * 1000),
                )
                or run
            )
            self.log_extraction_failed(
                business_id=business_id,
                run_id=run["run_id"],
                error=completed.get("degraded_reason") or "Structured extraction failed",
                degradation_level="full",
            )
            return LegalObligationExtractionRunResponse(
                run_id=run["run_id"],
                status="failed",
                message=self._extraction_message("failed", 0),
                document_ids=ready_document_ids,
                candidates_produced=0,
                candidates_accepted=0,
                candidates_dismissed=0,
                candidates_downgraded=0,
                candidates_rejected=0,
                degradation_level="full",
                degraded_reason=completed.get("degraded_reason"),
                skipped_document_ids=skipped_document_ids,
            )
        candidates = list(extraction_data.get("candidates") or [])
        coverage = self._source_coverage_from_ce(extraction_data)
        accepted_actions: list[dict[str, Any]] = []
        accepted = downgraded = rejected = 0
        for candidate in candidates:
            normalized = self._normalize_ce_obligation_candidate(
                candidate,
                matter=matter,
                document_ids=ready_document_ids,
                run_id=run["run_id"],
                source_coverage=coverage,
                model_name=ce_response.get("model_name"),
            )
            validation = self.extraction_validator.validate_obligation(
                normalized,
                matter_linked_doc_ids=ready_document_ids,
            )
            if validation.outcome == ValidationOutcome.REJECTED:
                rejected += 1
                continue
            next_candidate = dict(validation.candidate)
            if validation.outcome == ValidationOutcome.DOWNGRADED:
                downgraded += 1
                next_candidate["confidence"] = normalized.get("confidence")
                next_candidate["review_status"] = LegalObligationReviewStatus.cannot_determine.value
                next_candidate["trust_state"] = "cannot_determine"
                next_candidate["confidence_label"] = LegalConfidenceLabel.cannot_determine.value
            else:
                accepted += 1
            accepted_actions.append(next_candidate)

        created_actions = self.action_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=None,
            actions=accepted_actions,
        )
        status = "partial" if extraction_data.get("degradation_level") == "partial" else "completed"
        if extraction_data.get("status") == "partial":
            status = "partial"
        elif extraction_data.get("status") == "failed":
            status = "failed"
        token_usage = ce_response.get("token_usage") or {}
        completed = (
            self.complete_ai_extraction_run(
                business_id=business_id,
                run_id=run["run_id"],
                status=status,
                actual_tokens=(token_usage.get("total") if isinstance(token_usage, dict) else None),
                cost_units=None,
                candidates_produced=len(candidates),
                candidates_accepted=len(created_actions),
                candidates_dismissed=rejected,
                degradation_level=extraction_data.get("degradation_level") or "none",
                degraded_reason=extraction_data.get("degraded_reason"),
                duration_ms=int((perf_counter() - started_at) * 1000),
            )
            or run
        )
        self.log_extraction_validated(
            business_id=business_id,
            run_id=run["run_id"],
            accepted=accepted,
            downgraded=downgraded,
            rejected=rejected,
        )
        final_status = completed.get("status") or status
        if final_status in {"completed", "partial"}:
            self._mark_prior_extraction_replaced(
                business_id=business_id,
                matter_id=matter_id,
                superseded_run_id=run.get("supersedes_run_id"),
            )
        return LegalObligationExtractionRunResponse(
            run_id=run["run_id"],
            status=final_status,
            message=self._extraction_message(final_status, len(candidates)),
            document_ids=ready_document_ids,
            candidates_produced=len(candidates),
            candidates_accepted=len(created_actions),
            candidates_dismissed=rejected,
            candidates_downgraded=downgraded,
            candidates_rejected=rejected,
            degradation_level=completed.get("degradation_level") or "none",
            degraded_reason=completed.get("degraded_reason"),
            skipped_document_ids=skipped_document_ids,
            source_coverage=coverage,
        )

    def _obligation_extraction_preflight(
        self,
        *,
        business_id: str,
        matter_id: str,
        payload: ExtractLegalObligationsRequest,
    ) -> tuple[dict[str, Any], list[str], list[str]]:
        self._ensure_matter_editable(business_id, matter_id)
        matter = self._get_matter_or_raise(business_id, matter_id)
        if not self.context_engine_adapter:
            raise LegalProviderError(
                code="LEGAL_AI_EXTRACTION_NOT_CONFIGURED",
                message="Legal obligation extraction is not configured",
                provider="legal",
                status_code=503,
            )
        if not self.extraction_run_repository:
            raise LegalProviderError(
                code="LEGAL_AI_EXTRACTION_REPOSITORY_NOT_CONFIGURED",
                message="Legal AI extraction is not configured",
                provider="legal",
                status_code=503,
            )

        document_ids = self._resolve_extraction_document_ids(matter, payload.document_ids)
        document_scope = set(self.get_matter_document_scope(business_id, matter_id))
        out_of_scope = [document_id for document_id in document_ids if document_id not in document_scope]
        if out_of_scope:
            raise LegalProviderError(
                code="LEGAL_AI_DOCUMENT_SCOPE_VIOLATION",
                message="AI extraction can only use documents linked to this matter",
                provider="legal",
                status_code=400,
            )

        ready_document_ids, skipped_document_ids = self._ready_document_ids_for_extraction(
            business_id=business_id,
            document_ids=document_ids,
        )
        if not ready_document_ids:
            raise LegalProviderError(
                code="LEGAL_ORDER_DOCUMENTS_NOT_READY",
                message="No linked order documents are ready for obligation extraction",
                provider="legal",
                status_code=409,
            )
        return matter, ready_document_ids, skipped_document_ids

    def _resolve_extraction_document_ids(
        self,
        matter: dict[str, Any],
        requested_document_ids: list[str],
    ) -> list[str]:
        if requested_document_ids:
            return list(dict.fromkeys(requested_document_ids))
        order_document_ids = [
            link.get("document_id")
            for link in matter.get("linked_document_links") or []
            if link.get("document_id") and link.get("role") == LegalMatterDocumentRole.order.value
        ]
        return list(dict.fromkeys(order_document_ids))

    def _ready_document_ids_for_extraction(
        self,
        *,
        business_id: str,
        document_ids: list[str],
    ) -> tuple[list[str], list[str]]:
        ready: list[str] = []
        skipped: list[str] = []
        for document_id in document_ids:
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document:
                skipped.append(document_id)
                continue
            status = str(document.get("status") or "").lower()
            if status in {"processed", "completed"}:
                ready.append(document_id)
            else:
                skipped.append(document_id)
        return ready, skipped

    def _build_extraction_query(
        self,
        *,
        matter: dict[str, Any],
        business_id: str,
        document_ids: list[str],
    ) -> str:
        """Assemble the extraction query using the vertical prompts module.

        The query provides matter-specific context and extraction rules.
        The system prompt and template structure live in the MCP tool definition.
        CE is vertical-agnostic — it just passes this query through the pipeline.
        """
        from services.verticals.legal.matters.ai_extraction.prompts import build_legal_order_extraction_query

        matter_context = self._legal_extraction_context(
            business_id=business_id,
            matter=matter,
            document_ids=document_ids,
        )
        order_metadata = self._order_metadata_for_documents(matter, document_ids)
        return build_legal_order_extraction_query(
            matter_context=matter_context,
            order_metadata=order_metadata,
            document_ids=document_ids,
        )

    def _order_metadata_for_documents(
        self,
        matter: dict[str, Any],
        document_ids: list[str],
    ) -> list[dict[str, Any]]:
        matter_id = matter["matter_id"]
        order_actions = self.action_repository.list_order_actions_by_matter(
            business_id=matter["business_id"],
            matter_id=matter_id,
        )
        metadata: list[dict[str, Any]] = []
        for document_id in document_ids:
            action = next(
                (
                    item
                    for item in order_actions
                    if item.get("source_order_document_id") == document_id
                    or item.get("source_document_id") == document_id
                ),
                None,
            )
            metadata.append(
                {
                    "document_id": document_id,
                    "order_id": (action or {}).get("source_order_id"),
                    "source_ref": (action or {}).get("source_ref"),
                    "source_order_pdf_status": (action or {}).get("source_order_pdf_status"),
                }
            )
        return metadata
