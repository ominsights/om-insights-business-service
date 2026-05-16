"""Legal matter readiness workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *


class LegalMatterReadinessMixin:
    """Internal workflow slice mixed into LegalMatterService."""

    def prepare_readiness_packet(
        self,
        business_id: str,
        matter_id: str,
        *,
        generated_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        return self.readiness_service.prepare_packet(
            business_id,
            matter_id,
            generated_by=generated_by,
        )

    def prepare_readiness_packet_with_ai(
        self,
        business_id: str,
        matter_id: str,
        *,
        generated_by: str,
        ce_available: bool = True,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        return self.readiness_service.prepare_readiness_packet_with_ai(
            business_id,
            matter_id,
            generated_by=generated_by,
            ce_available=ce_available,
        )

    def augment_readiness_packet(
        self,
        business_id: str,
        matter_id: str,
        payload: AugmentLegalReadinessRequest,
        *,
        generated_by: str,
        plan_code: PlanCode | str,
    ) -> dict[str, Any]:
        """Progressively add sourced AI sections to an existing deterministic packet."""

        started_at = perf_counter()
        self._ensure_matter_editable(business_id, matter_id)
        matter = self._get_matter_or_raise(business_id, matter_id)
        base_packet = self._readiness_base_packet(
            business_id=business_id,
            matter_id=matter_id,
            packet_id=payload.base_packet_id,
            generated_by=generated_by,
        )
        document_ids = self.get_matter_document_scope(business_id, matter_id)
        run_id = f"readiness-{uuid4()}"
        if not document_ids:
            result = AIReadinessAugmentationResult(
                status="failed",
                degradation_level="full",
                degraded_reason="AI enhancement needs linked matter documents",
                degraded_sections=[
                    "last_order_summary",
                    "next_hearing_preparation",
                    "missing_untrusted_inputs",
                ],
                sections=[],
            )
            return self.readiness_service.create_augmented_packet(
                base_packet,
                result,
                generated_by=generated_by,
                run_id=run_id,
                model_name=None,
            )
        if not self.context_engine_adapter:
            result = AIReadinessAugmentationResult(
                status="failed",
                degradation_level="full",
                degraded_reason="AI enhancement unavailable",
                degraded_sections=[
                    "last_order_summary",
                    "next_hearing_preparation",
                    "missing_untrusted_inputs",
                ],
                sections=[],
            )
            return self.readiness_service.create_augmented_packet(
                base_packet,
                result,
                generated_by=generated_by,
                run_id=run_id,
                model_name=None,
            )

        token_budget = self.derive_token_budget(plan_code, "readiness_augmentation")
        matter_context = self.readiness_service.build_matter_readiness_context(
            business_id, matter_id
        )
        matter_context_payload = matter_context.model_dump(mode="json")
        context_stats = self._readiness_context_stats(matter_context_payload)
        logger.info(
            "Legal readiness augmentation attempted",
            component="LegalMatterService",
            operation="readiness_augmentation_attempted",
            business_id=business_id,
            matter_id=matter_id,
            document_count=len(document_ids),
            token_budget=token_budget,
            context_payload_bytes=context_stats["payload_bytes"],
            context_counts=context_stats["counts"],
        )
        ce_payload = {
            "business_id": business_id,
            "user_id": generated_by,
            "domain": "legal",
            "tier": self._ce_tier_for_plan(plan_code),
            "document_ids": document_ids,
            "project_id": (matter.get("linked_project_id") or None),
            "query": self._build_readiness_augmentation_query(
                matter_context=matter_context_payload,
                document_ids=document_ids,
            ),
            "response_mode": "raw_json",
            "token_budget": token_budget,
            "active_tools": ["legal_readiness_augmentation"],
            "request_id": run_id,
            "metadata": {
                "operation": "structured_extraction",
                "vertical": "legal",
                "matter_id": matter_id,
                "readiness_packet_id": base_packet.get("packet_id"),
                "matter_context": matter_context_payload,
                "context_stats": context_stats,
            },
        }
        try:
            ce_response = self.context_engine_adapter.extract_structured(
                ce_payload, request_id=run_id
            )
        except (
            ContextEngineTimeoutError,
            ContextEngineUnavailableError,
            ContextEngineAdapterError,
        ) as exc:
            result = AIReadinessAugmentationResult(
                status="failed",
                degradation_level="full",
                degraded_reason=str(exc),
                degraded_sections=[
                    "last_order_summary",
                    "next_hearing_preparation",
                    "missing_untrusted_inputs",
                ],
                sections=[],
            )
            return self.readiness_service.create_augmented_packet(
                base_packet,
                result,
                generated_by=generated_by,
                run_id=run_id,
                model_name=None,
            )

        result = self._readiness_augmentation_result_from_ce(
            ce_response=ce_response,
            document_ids=document_ids,
        )
        result.token_usage.update(
            {
                "latency_ms": int((perf_counter() - started_at) * 1000),
                "token_budget": token_budget,
            }
        )
        return self.readiness_service.create_augmented_packet(
            base_packet,
            result,
            generated_by=generated_by,
            run_id=run_id,
            model_name=result.model_name or ce_response.get("model_name"),
        )

    def get_latest_readiness_packet(
        self, business_id: str, matter_id: str
    ) -> dict[str, Any] | None:
        return self.readiness_service.get_latest_packet(business_id, matter_id)

    def get_readiness_packet(
        self,
        business_id: str,
        matter_id: str,
        packet_id: str,
    ) -> dict[str, Any] | None:
        return self.readiness_service.get_packet(business_id, matter_id, packet_id)

    def submit_readiness_packet_feedback(
        self,
        business_id: str,
        matter_id: str,
        packet_id: str,
        payload: LegalReadinessPacketFeedbackRequest,
        *,
        feedback_by: str,
    ) -> dict[str, Any] | None:
        """Submit lawyer feedback through the readiness domain service boundary."""
        return self.readiness_service.submit_feedback(
            business_id,
            matter_id,
            packet_id,
            missed_important=payload.missed_important,
            feedback_text=payload.feedback_text,
            feedback_by=feedback_by,
        )

    def _readiness_base_packet(
        self,
        *,
        business_id: str,
        matter_id: str,
        packet_id: str | None,
        generated_by: str,
    ) -> dict[str, Any]:
        if packet_id:
            packet = self.readiness_service.get_packet(
                business_id, matter_id, packet_id
            )
            if not packet:
                raise LegalProviderError(
                    code="LEGAL_READINESS_PACKET_NOT_FOUND",
                    message="Readiness packet not found",
                    provider="legal",
                    status_code=404,
                )
            return packet
        packet = self.readiness_service.get_latest_packet(business_id, matter_id)
        if packet:
            return packet
        return self.readiness_service.prepare_packet(
            business_id,
            matter_id,
            generated_by=generated_by,
        )

    def _build_readiness_augmentation_query(
        self,
        *,
        matter_context: dict[str, Any],
        document_ids: list[str],
    ) -> str:
        from services.verticals.legal.matters.ai_extraction.prompts import (
            build_legal_readiness_augmentation_query,
        )

        return build_legal_readiness_augmentation_query(
            matter_context=matter_context,
            document_ids=document_ids,
        )

    def _readiness_context_stats(
        self, matter_context: dict[str, Any]
    ) -> dict[str, Any]:
        """Return non-sensitive context-size stats for readiness augmentation monitoring."""

        payload = json.dumps(
            matter_context, separators=(",", ":"), sort_keys=True, default=str
        )
        count_keys = [
            "document_ids",
            "timeline_highlights",
            "hearing_notes",
            "verified_obligations",
            "missing_or_untrusted_inputs",
            "linked_documents",
            "change_signals",
            "staleness_warnings",
        ]
        return {
            "payload_bytes": len(payload.encode("utf-8")),
            "counts": {key: len(matter_context.get(key) or []) for key in count_keys},
        }

    def _readiness_augmentation_result_from_ce(
        self,
        *,
        ce_response: dict[str, Any],
        document_ids: list[str],
    ) -> AIReadinessAugmentationResult:
        data = self._parse_ce_extraction_response(ce_response)
        if data.get("status") == "failed":
            return AIReadinessAugmentationResult(
                status="failed",
                degradation_level="full",
                degraded_reason=data.get("degraded_reason")
                or "Readiness augmentation failed",
                degraded_sections=[
                    "last_order_summary",
                    "next_hearing_preparation",
                    "missing_untrusted_inputs",
                ],
                sections=[],
                token_usage=ce_response.get("token_usage") or {},
                model_name=ce_response.get("model_name"),
            )

        accepted_sections: list[AIReadinessSectionCandidate] = []
        rejected = 0
        downgraded = 0
        for raw_section in data.get("sections") or []:
            if not isinstance(raw_section, dict):
                rejected += 1
                continue
            try:
                candidate = AIReadinessSectionCandidate.model_validate(raw_section)
            except Exception:
                rejected += 1
                continue
            validation = self.extraction_validator.validate_packet_section(
                candidate.model_dump(mode="json"),
                matter_linked_doc_ids=document_ids,
            )
            if validation.outcome == ValidationOutcome.REJECTED:
                rejected += 1
                continue
            if validation.outcome == ValidationOutcome.DOWNGRADED:
                downgraded += 1
                candidate = candidate.model_copy(
                    update={
                        "trust_state": "cannot_determine",
                        "confidence": "cannot_determine",
                        "warnings": [*candidate.warnings, validation.reason],
                    }
                )
            accepted_sections.append(candidate)

        valid_section_keys = {
            "last_order_summary",
            "next_hearing_preparation",
            "missing_untrusted_inputs",
        }
        raw_status = str(data.get("status") or "completed")
        status = (
            raw_status if raw_status in {"completed", "partial", "failed"} else "failed"
        )
        raw_degradation_level = str(
            data.get("degradation_level") or ("full" if status == "failed" else "none")
        )
        degradation_level = (
            raw_degradation_level
            if raw_degradation_level in {"none", "partial", "full"}
            else "full"
        )
        raw_degraded_sections = data.get("degraded_sections") or []
        if not isinstance(raw_degraded_sections, list):
            raw_degraded_sections = []
        degraded_sections = [
            section_key
            for section_key in raw_degraded_sections
            if section_key in valid_section_keys
        ]
        degraded_reason = data.get("degraded_reason")
        if rejected or downgraded:
            degradation_level = "partial" if accepted_sections else "full"
            status = "partial" if accepted_sections else "failed"
            degraded_reason = (
                degraded_reason
                or f"{rejected} rejected and {downgraded} downgraded AI readiness section(s)"
            )
        if not accepted_sections and status != "failed":
            status = "failed"
            degradation_level = "full"
            degraded_reason = (
                degraded_reason or "No valid AI readiness sections were returned"
            )

        return AIReadinessAugmentationResult(
            status=status,
            degradation_level=degradation_level,
            degraded_reason=degraded_reason,
            degraded_sections=degraded_sections
            or (
                []
                if accepted_sections
                else [
                    "last_order_summary",
                    "next_hearing_preparation",
                    "missing_untrusted_inputs",
                ]
            ),
            coverage_estimate=data.get("coverage_estimate"),
            sections=accepted_sections,
            token_usage=ce_response.get("token_usage") or {},
            model_name=ce_response.get("model_name"),
        )

    def _source_coverage_from_ce(
        self, ce_response: dict[str, Any]
    ) -> LegalSourceCoverage:
        raw = ce_response.get("source_coverage") or ce_response
        unreadable = raw.get("pages_unreadable") or []
        if isinstance(unreadable, int):
            unreadable = list(range(1, unreadable + 1))
        pages_analyzed = int(raw.get("pages_analyzed") or 0)
        pages_total = raw.get("pages_total")
        coverage_estimate = raw.get("coverage_estimate")
        if coverage_estimate is None and pages_total:
            try:
                coverage_estimate = pages_analyzed / int(pages_total)
            except (TypeError, ValueError, ZeroDivisionError):
                coverage_estimate = None
        return LegalSourceCoverage(
            pages_analyzed=pages_analyzed,
            pages_total=pages_total,
            pages_unreadable=[
                int(page) for page in unreadable if str(page).strip().isdigit()
            ],
            language_confidence=raw.get("language_confidence"),
            coverage_estimate=coverage_estimate,
        )

    def _ce_tier_for_plan(self, plan_code: PlanCode | str) -> str:
        return ce_tier_for_plan(plan_code)
