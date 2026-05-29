"""Worker-side processing for Legal matter intelligence briefs.

The worker has one CE path. It can generate an initial brief or a delta-aware
complete refresh, but both use the same tool and response parser. This removes
the old patch-application branch where BS had to guess how to mutate an LLM
summary safely.
"""

from __future__ import annotations

from typing import Any

from services.context_engine.errors import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.verticals.legal.matters.summary.constants import MATTER_AI_SUMMARY_ACTION
from services.verticals.legal.matters.summary.current_status import LegalMatterCurrentStatusProjector
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract
from services.verticals.legal.policies.matter_summary_temporal_truth import apply_matter_summary_temporal_guard


class LegalMatterAISummaryWorkerWorkflowMixin(LegalMatterAISummaryHostContract):
    """Process queued matter-summary messages and persist terminal status."""

    def process_matter_ai_summary_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process one queued worker message created from a durable summary row."""

        if message.get("action") != MATTER_AI_SUMMARY_ACTION:
            raise ValueError("Unsupported Legal matter AI summary worker action")
        business_id = self._required_message_string(message, "business_id")
        matter_id = self._required_message_string(message, "matter_id")
        summary_id = self._required_message_string(message, "summary_id")
        summary = self._matter_ai_summary_record(
            business_id=business_id,
            summary_id=summary_id,
        )
        if not summary:
            raise ValueError("Legal matter AI summary record was not found")
        if summary.get("status") == "completed":
            return summary
        if summary.get("status") == "superseded":
            return None
        if summary.get("status") != "pending":
            return summary

        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal matter not found",
            )
        snapshot_id = str(
            summary.get("source_snapshot_id")
            or message.get("source_snapshot_id")
            or matter.get("last_refresh_snapshot_id")
            or matter.get("import_snapshot_id")
            or ""
        ).strip()
        snapshot = self.snapshot_repository.find_by_id(
            business_id,
            snapshot_id,
            include_expired=True,
        ) if snapshot_id else None
        if not snapshot:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal court source snapshot not found",
            )
        normalized_payload = self._normalized_payload_from_snapshot(snapshot)
        if not normalized_payload:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal court source snapshot has no normalized payload",
            )

        base_summary = self._base_summary_for_run(business_id=business_id, summary=summary)
        source_context, full_manifest, covered_manifest = self._source_context_for_summary(
            business_id=business_id,
            matter=matter,
            summary=summary,
            base_summary=base_summary,
        )
        if not self._summary_source_hash_matches(
            summary=summary,
            normalized_payload=normalized_payload,
            full_manifest=full_manifest,
            source_context=source_context,
        ):
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal matter intelligence source state changed before generation",
                warnings=[
                    {
                        "code": "LEGAL_MATTER_INTELLIGENCE_SOURCE_CHANGED",
                        "message": "The source state changed before the brief worker ran. Request a fresh brief.",
                    }
                ],
            )
        return self._generate_matter_ai_summary(
            business_id=business_id,
            matter=matter,
            summary=summary,
            normalized_payload=normalized_payload,
            base_summary=base_summary,
            source_context=source_context,
            source_manifest=covered_manifest or summary.get("source_manifest") or {},
        )

    def _generate_matter_ai_summary(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        normalized_payload: dict[str, Any],
        base_summary: dict[str, Any] | None = None,
        source_context: dict[str, Any] | None = None,
        source_manifest: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Generate and persist one complete brief from verified source state."""

        if not self.context_engine_adapter:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason="Context Engine adapter is not configured",
            )
        self.matter_ai_summary_repository.mark_started(
            business_id=business_id,
            summary_id=summary["summary_id"],
        )
        run_id = self._request_id(business_id, operation="matter-intelligence-brief")
        generation_mode = str(summary.get("generation_mode") or "initial")
        research_policy = str(summary.get("research_policy") or "bounded_research")
        recommendation = (
            self._research_recommendation(
                base_summary=base_summary,
                source_delta=(source_context or {}).get("source_delta") or {},
                full_manifest=(source_context or {}).get("source_manifest") or {},
            )
            if base_summary
            else self._empty_research_recommendation()
        )
        matter_intelligence_packet = self._build_matter_intelligence_packet(
            matter=matter,
            normalized_payload=normalized_payload,
            generation_mode=generation_mode,
            research_policy=research_policy,
            source_context=source_context or {},
            previous_summary=base_summary,
            research_recommendation=recommendation,
        )
        current_research = self._research_for_current_run(
            business_id=business_id,
            matter=matter,
            summary=summary,
            run_id=run_id,
            research_policy=research_policy,
            matter_intelligence_packet=matter_intelligence_packet,
        )
        if current_research.get("blocked"):
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=current_research.get("failure_reason") or "Legal research unavailable",
                warnings=current_research.get("warnings") or [],
            )
        if current_research:
            matter_intelligence_packet = self._build_matter_intelligence_packet(
                matter=matter,
                normalized_payload=normalized_payload,
                generation_mode=generation_mode,
                research_policy=research_policy,
                source_context=source_context or {},
                previous_summary=base_summary,
                research_recommendation=recommendation,
                current_research=current_research,
            )
        classification = self._classify_legal_summary_source(
            matter=matter,
            normalized_payload=normalized_payload,
            matter_intelligence_packet=matter_intelligence_packet,
        )
        payload = self._matter_ai_summary_ce_payload(
            business_id=business_id,
            matter=matter,
            summary=summary,
            run_id=run_id,
            matter_intelligence_packet=matter_intelligence_packet,
        )
        schema_attempts: list[dict[str, Any]] = []
        try:
            parsed = self._extract_initial_summary_with_schema_retries(
                payload=payload,
                run_id=run_id,
                schema_attempts=schema_attempts,
            )
            parsed["summary_sections"], temporal_warnings = apply_matter_summary_temporal_guard(
                summary_sections=parsed["summary_sections"],
                matter_facts=matter,
            )
            if temporal_warnings:
                parsed["warnings"] = [*parsed["warnings"], *temporal_warnings]
            projected_status = LegalMatterCurrentStatusProjector().project_from_normalized_snapshot(
                matter=matter,
                normalized_payload=normalized_payload,
            )
            if projected_status:
                parsed["summary_sections"]["current_status"] = projected_status["value"]
            research_results, research_manifest = self._research_output_for_policy(
                parsed=parsed,
                base_summary=base_summary,
                research_policy=research_policy,
                current_research=current_research,
            )
            if isinstance(current_research.get("warnings"), list):
                parsed["warnings"] = [*parsed["warnings"], *current_research.get("warnings", [])]
            brief_change_summary = self._brief_change_summary(
                parsed=parsed,
                base_summary=base_summary,
                summary_sections=parsed["summary_sections"],
            )
            validation_result = self._validate_legal_summary_specificity(
                business_id=business_id,
                matter_id=matter["matter_id"],
                summary_id=summary["summary_id"],
                workflow=generation_mode,
                classification=classification,
                summary_sections=parsed["summary_sections"],
                research_results=research_results,
            )
        except (
            ContextEngineTimeoutError,
            ContextEngineUnavailableError,
            ContextEngineAdapterError,
        ) as exc:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=str(exc),
            )
        except ValueError as exc:
            model_metadata: dict[str, Any] = {"raw_response_status": "invalid_schema"}
            if schema_attempts:
                model_metadata["schema_attempts"] = schema_attempts
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=str(exc),
                model_metadata=model_metadata,
            )

        if validation_result.action == "reject":
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason="Legal intelligence specificity validation failed",
                warnings=validation_result.warnings,
                model_metadata={
                    **parsed["model_metadata"],
                    "ce_request_id": run_id,
                    "summary_source_hash": summary.get("summary_source_hash"),
                    "legal_intelligence": self._legal_intelligence_metadata(
                        classification=classification,
                        validation_result=validation_result,
                    ),
                },
            )

        completed = self.matter_ai_summary_repository.mark_completed(
            business_id=business_id,
            summary_id=summary["summary_id"],
            summary_sections=parsed["summary_sections"],
            research_results=research_results,
            research_manifest=research_manifest,
            brief_change_summary=brief_change_summary,
            warnings=[*parsed["warnings"], *validation_result.warnings],
            model_metadata={
                **parsed["model_metadata"],
                "ce_request_id": run_id,
                "summary_source_hash": summary.get("summary_source_hash"),
                "summary_input_hash": summary.get("summary_input_hash"),
                "legal_intelligence": self._legal_intelligence_metadata(
                    classification=classification,
                    validation_result=validation_result,
                ),
            },
            source_manifest=source_manifest or summary.get("source_manifest") or {},
            change_log=brief_change_summary.get("change_log") if isinstance(brief_change_summary, dict) else [],
        )
        if completed:
            self.repository.mark_intelligence_brief_refreshed(business_id, matter["matter_id"], pending_count=0)
        return completed

    def _research_for_current_run(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        run_id: str,
        research_policy: str,
        matter_intelligence_packet: dict[str, Any],
    ) -> dict[str, Any]:
        """Fetch provider-backed research only for paths that explicitly ask for it.

        The summary tool is intentionally not asked to "perform research" inside
        a template prompt. When research is desired, the worker makes a separate
        CE call to the existing MCP research chain and then gives the resulting
        bounded artifact to the complete-brief tool.
        """

        if research_policy not in {"bounded_research", "refresh_research"}:
            return {}
        research_run_id = f"{run_id}:research"
        payload = self._matter_ai_summary_research_ce_payload(
            business_id=business_id,
            matter=matter,
            summary=summary,
            run_id=research_run_id,
            matter_intelligence_packet=matter_intelligence_packet,
        )
        try:
            ce_response = self.context_engine_adapter.extract_structured(payload, request_id=research_run_id)
        except (
            ContextEngineTimeoutError,
            ContextEngineUnavailableError,
            ContextEngineAdapterError,
        ) as exc:
            warning = {
                "code": "LEGAL_MATTER_INTELLIGENCE_RESEARCH_UNAVAILABLE",
                "message": "Provider-backed legal research was unavailable for this brief run.",
            }
            if research_policy == "refresh_research":
                return {
                    "blocked": True,
                    "failure_reason": str(exc),
                    "warnings": [warning],
                }
            return {
                "research_policy_hint": research_policy,
                "research_results": {},
                "research_manifest": {},
                "warnings": [warning],
            }
        research = self._research_from_ce_response(ce_response)
        if research_policy == "refresh_research" and research.get("research_status") in {"failed", "error"}:
            return {
                "blocked": True,
                "failure_reason": "Provider-backed legal research failed",
                "warnings": research.get("warnings") or [],
            }
        return {
            "research_policy_hint": research_policy,
            **research,
        }

    def _research_from_ce_response(self, ce_response: dict[str, Any]) -> dict[str, Any]:
        """Extract research artifacts from a CE response without assuming one exact envelope."""

        structured = ce_response.get("structured_data")
        structured = structured if isinstance(structured, dict) else {}
        artifact_outputs = ce_response.get("artifact_outputs")
        artifact_outputs = artifact_outputs if isinstance(artifact_outputs, dict) else {}
        status = str(structured.get("status") or ce_response.get("status") or "").strip().lower()

        research_results = self._first_dict(
            artifact_outputs.get("research_results"),
            structured.get("research_results"),
            self._nested_dict(structured, "data", "research_results"),
            self._nested_dict(structured, "research_results", "research_results"),
        )
        research_manifest = self._first_dict(
            artifact_outputs.get("research_manifest"),
            structured.get("research_manifest"),
            self._nested_dict(structured, "data", "research_manifest"),
        )
        warnings = structured.get("warnings") if isinstance(structured.get("warnings"), list) else []
        if not warnings and isinstance(research_results.get("warnings"), list):
            warnings = research_results.get("warnings") or []
        if status in {"failed", "error"} and not warnings:
            warnings = [
                {
                    "code": "LEGAL_MATTER_INTELLIGENCE_RESEARCH_FAILED",
                    "message": "Provider-backed legal research failed for this brief run.",
                }
            ]
        return {
            "research_status": status or "unknown",
            "research_results": research_results,
            "research_manifest": research_manifest,
            "warnings": warnings,
        }

    def _extract_initial_summary_with_schema_retries(
        self,
        *,
        payload: dict[str, Any],
        run_id: str,
        schema_attempts: list[dict[str, Any]],
    ) -> dict[str, Any]:
        retry_attempts = max(
            0,
            min(2, int(getattr(self.settings, "matter_ai_summary_ce_schema_retry_attempts", 1) or 0)),
        )
        last_error: ValueError | None = None
        for attempt in range(retry_attempts + 1):
            request_id = run_id if attempt == 0 else f"{run_id}:schema-retry-{attempt}"
            ce_response = self.context_engine_adapter.extract_structured(payload, request_id=request_id)
            try:
                parsed = self._matter_ai_summary_from_ce_response(ce_response)
            except ValueError as exc:
                last_error = exc
                schema_attempts.append(self._summary_schema_attempt_metadata(ce_response, attempt=attempt, error=exc))
                if attempt < retry_attempts and self._is_retryable_initial_summary_schema_error(exc, ce_response):
                    continue
                raise
            if schema_attempts:
                metadata = parsed.setdefault("model_metadata", {})
                metadata["schema_retry_count"] = len(schema_attempts)
                metadata["schema_attempts"] = schema_attempts
            return parsed
        raise last_error or ValueError("CE response did not include matter_ai_summary")

    def _is_retryable_initial_summary_schema_error(self, exc: ValueError, ce_response: dict[str, Any]) -> bool:
        reason = str(exc).lower()
        structured = ce_response.get("structured_data")
        status = str((structured or {}).get("status") if isinstance(structured, dict) else "").strip().lower()
        return (
            "matter_ai_summary" in reason
            or "summary_sections" in reason
            or "invalid json" in reason
            or "empty ce matter summary response" in reason
            or "non-object json" in reason
            or status == "failed"
        )

    def _summary_schema_attempt_metadata(
        self,
        ce_response: dict[str, Any],
        *,
        attempt: int,
        error: ValueError,
    ) -> dict[str, Any]:
        structured = ce_response.get("structured_data")
        response_text = str(ce_response.get("response") or "").strip()
        metadata: dict[str, Any] = {
            "attempt": attempt + 1,
            "error": str(error)[:600],
            "model_name": ce_response.get("model_name"),
            "has_structured_data": isinstance(structured, dict),
            "tools_used": ce_response.get("tools_used") if isinstance(ce_response.get("tools_used"), list) else [],
        }
        if isinstance(structured, dict):
            metadata["structured_status"] = structured.get("status")
            metadata["degradation_level"] = structured.get("degradation_level")
            metadata["degraded_reason"] = str(structured.get("degraded_reason") or "")[:600] or None
            metadata["structured_keys"] = sorted(str(key) for key in structured.keys())[:20]
        else:
            metadata["response_prefix"] = response_text[:160]
        return metadata

    def _matter_ai_summary_record(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        if not self.matter_ai_summary_repository:
            return None
        return self.matter_ai_summary_repository.find_by_id(
            business_id=business_id,
            summary_id=summary_id,
        )

    def _required_message_string(self, message: dict[str, Any], key: str) -> str:
        value = str(message.get(key) or "").strip()
        if not value:
            raise ValueError(f"Legal matter AI summary worker message missing {key}")
        return value

    @staticmethod
    def _first_dict(*values: Any) -> dict[str, Any]:
        for value in values:
            if isinstance(value, dict) and value:
                return value
        return {}

    @staticmethod
    def _nested_dict(value: dict[str, Any], *path: str) -> dict[str, Any]:
        current: Any = value
        for key in path:
            if not isinstance(current, dict):
                return {}
            current = current.get(key)
        return current if isinstance(current, dict) else {}

    def _base_summary_for_run(self, *, business_id: str, summary: dict[str, Any]) -> dict[str, Any] | None:
        base_summary_id = summary.get("base_summary_id")
        if not base_summary_id:
            return None
        return self.matter_ai_summary_repository.find_by_id(
            business_id=business_id,
            summary_id=str(base_summary_id),
        )

    def _summary_source_hash_matches(
        self,
        *,
        summary: dict[str, Any],
        normalized_payload: dict[str, Any],
        full_manifest: dict[str, Any],
        source_context: dict[str, Any] | None = None,
    ) -> bool:
        if summary.get("generation_mode") == "delta_aware_refresh":
            if not full_manifest:
                return True
            source_delta = (source_context or {}).get("source_delta") if isinstance(source_context, dict) else {}
            expected = self._delta_refresh_summary_source_hash(
                full_manifest=full_manifest,
                source_delta_hash=(source_delta or {}).get("delta_hash"),
                base_summary_id=summary.get("base_summary_id"),
            )
            return expected == summary.get("summary_source_hash")
        source_hash = self.matter_ai_summary_repository.summary_source_hash_for_payload(normalized_payload)
        return source_hash == summary.get("summary_source_hash")

    def _research_output_for_policy(
        self,
        *,
        parsed: dict[str, Any],
        base_summary: dict[str, Any] | None,
        research_policy: str,
        current_research: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        research_results = parsed.get("research_results") if isinstance(parsed.get("research_results"), dict) else {}
        research_manifest = parsed.get("research_manifest") if isinstance(parsed.get("research_manifest"), dict) else {}
        current_research = current_research if isinstance(current_research, dict) else {}
        if research_policy in {"bounded_research", "refresh_research"}:
            if not research_results:
                research_results = current_research.get("research_results") or {}
            if not research_manifest:
                research_manifest = current_research.get("research_manifest") or {}
        if research_policy == "reuse_existing" and base_summary:
            if not research_results:
                research_results = base_summary.get("research_results") or {}
            if not research_manifest:
                research_manifest = base_summary.get("research_manifest") or {}
        return research_results or {}, research_manifest or {}

    def _brief_change_summary(
        self,
        *,
        parsed: dict[str, Any],
        base_summary: dict[str, Any] | None,
        summary_sections: dict[str, Any],
    ) -> dict[str, Any]:
        value = parsed.get("brief_change_summary")
        if isinstance(value, dict) and value:
            return value
        if not base_summary:
            return {
                "update_scope": "initial",
                "headline": "Initial matter intelligence brief generated.",
                "changed_sections": sorted(summary_sections),
                "preserved_sections": [],
                "change_log": [],
            }
        previous = (
            base_summary.get("summary_sections")
            if isinstance(base_summary.get("summary_sections"), dict)
            else {}
        )
        changed = [key for key, value in summary_sections.items() if value != previous.get(key)]
        preserved = [key for key, value in summary_sections.items() if value == previous.get(key)]
        return {
            "update_scope": "material" if changed else "none",
            "headline": f"{len(changed)} section(s) updated." if changed else "No material changes.",
            "changed_sections": sorted(changed),
            "preserved_sections": sorted(preserved),
            "change_log": [
                {"section": section, "operation": "updated", "reason": "Section changed after source refresh."}
                for section in sorted(changed)
            ],
        }

    def _legal_intelligence_classification_from_packet(self, matter_intelligence_packet: dict[str, Any]):
        payload = (
            ((matter_intelligence_packet.get("provider_evidence") or {}).get("legal_intelligence"))
            if isinstance(matter_intelligence_packet, dict)
            else None
        )
        if not payload:
            return None
        from models.verticals.legal import LegalCourtPayloadClassification

        return LegalCourtPayloadClassification.model_validate(payload)

    def _classify_legal_summary_source(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
        matter_intelligence_packet: dict[str, Any],
    ):
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if legal_intelligence:
            classification = legal_intelligence.classify_court_payload(
                matter=matter,
                normalized_payload=normalized_payload,
            )
            if classification:
                return classification
        return self._legal_intelligence_classification_from_packet(matter_intelligence_packet)

    def _validate_legal_summary_specificity(
        self,
        *,
        business_id: str,
        matter_id: str,
        summary_id: str,
        workflow: str,
        classification,
        summary_sections: dict[str, Any],
        research_results: dict[str, Any],
    ):
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if not legal_intelligence:
            from models.verticals.legal import LegalSpecificityValidationResult

            return LegalSpecificityValidationResult(mode="observe", valid=True, action="pass")
        result = legal_intelligence.validate_summary_sections(
            summary_sections=summary_sections,
            classification=classification,
            research_results=research_results,
            workflow=workflow,
        )
        legal_intelligence.record_observation(
            business_id=business_id,
            matter_id=matter_id,
            workflow=workflow,
            summary_id=summary_id,
            classification=classification,
            validation_result=result,
        )
        return result

    def _legal_intelligence_metadata(self, *, classification, validation_result) -> dict[str, Any]:
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if not legal_intelligence:
            return {"enabled": False}
        return legal_intelligence.compact_metadata(
            classification=classification,
            validation_result=validation_result,
        )
