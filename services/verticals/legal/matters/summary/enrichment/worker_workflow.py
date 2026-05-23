"""Worker processing for Legal matter summary enrichment."""

from __future__ import annotations

from typing import Any

from services.context_engine.errors import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.verticals.legal.matters.source_context.source_ref_resolver import MatterSourceRefResolver
from services.verticals.legal.matters.summary.constants import MATTER_AI_SUMMARY_ENRICHMENT_ACTION
from services.verticals.legal.matters.summary.enrichment.ce_request import (
    matter_ai_summary_enrichment_ce_payload,
)
from services.verticals.legal.matters.summary.enrichment.ce_response import (
    matter_ai_summary_patch_from_ce_response,
)
from services.verticals.legal.matters.summary.enrichment.patch_applier import (
    LegalMatterSummaryPatchApplier,
)
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummaryEnrichmentWorkerWorkflowMixin(LegalMatterAISummaryHostContract):
    """Process source-backed summary enrichment messages."""

    def process_matter_ai_summary_enrichment_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        if message.get("action") != MATTER_AI_SUMMARY_ENRICHMENT_ACTION:
            raise ValueError("Unsupported Legal matter AI summary enrichment worker action")
        business_id = self._required_message_string(message, "business_id")
        matter_id = self._required_message_string(message, "matter_id")
        summary_id = self._required_message_string(message, "summary_id")
        summary = self._matter_ai_summary_record(business_id=business_id, summary_id=summary_id)
        if not summary:
            raise ValueError("Legal matter AI summary enrichment record was not found")
        if summary.get("status") == "completed":
            return summary
        if summary.get("generation_mode") != "enrichment":
            raise ValueError("Legal matter AI summary record is not an enrichment run")
        return self._enrich_matter_ai_summary(business_id=business_id, matter_id=matter_id, summary=summary)

    def _enrich_matter_ai_summary(
        self,
        *,
        business_id: str,
        matter_id: str,
        summary: dict[str, Any],
    ) -> dict[str, Any] | None:
        if not self.context_engine_adapter:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason="Context Engine adapter is not configured",
            )
        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason="Legal matter not found",
            )
        base_summary_id = summary.get("base_summary_id")
        base_summary = (
            self.matter_ai_summary_repository.find_by_id(business_id=business_id, summary_id=base_summary_id)
            if base_summary_id
            else None
        )
        latest_completed = self.matter_ai_summary_repository.find_latest_completed(
            business_id=business_id,
            matter_id=matter_id,
        )
        if not base_summary or base_summary.get("status") != "completed":
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason="Base summary is no longer available for enrichment",
            )
        if not latest_completed or latest_completed.get("summary_id") != base_summary.get("summary_id"):
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason="Base summary is no longer the latest completed summary",
            )

        self.matter_ai_summary_repository.mark_started(
            business_id=business_id,
            summary_id=summary["summary_id"],
        )
        packet, _full_manifest, _source_delta, covered_manifest = self._build_matter_source_context(
            business_id=business_id,
            matter=matter,
            base_summary=base_summary,
        )
        classification = self._legal_intelligence_classification_for_enrichment(
            matter=matter,
            matter_source_packet=packet,
        )
        run_id = self._request_id(business_id, operation="matter-summary-enrichment")
        payload = matter_ai_summary_enrichment_ce_payload(
            service=self,
            business_id=business_id,
            matter=matter,
            summary=summary,
            run_id=run_id,
            matter_source_packet=packet,
        )
        try:
            ce_response = self.context_engine_adapter.extract_structured(payload, request_id=run_id)
            parsed = matter_ai_summary_patch_from_ce_response(ce_response)
            parsed["patch"], validation_result = self._filter_legal_summary_enrichment_patch(
                business_id=business_id,
                matter_id=matter_id,
                summary_id=summary["summary_id"],
                classification=classification,
                matter_source_packet=packet,
                parsed=parsed,
            )
            applied = self._apply_matter_summary_patch(
                business_id=business_id,
                matter=matter,
                base_summary=base_summary,
                matter_source_packet=packet,
                patch=parsed["patch"],
            )
            applied = self._add_legal_intelligence_patch_rejections(
                applied=applied,
                validation_result=validation_result,
                original_patch_operations=parsed.get("original_patch_operations") or [],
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
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=str(exc),
                model_metadata={"raw_response_status": "invalid_schema"},
            )

        if applied["rejected_count"] and not applied["accepted_count"] and parsed["patch"].get("patch_operations"):
            if self._all_rejections_are_non_mutating_noops(applied["patch_history"]):
                return self._complete_enrichment_summary(
                    business_id=business_id,
                    matter_id=matter_id,
                    summary=summary,
                    base_summary=base_summary,
                    parsed=parsed,
                    applied=applied,
                    covered_manifest=covered_manifest,
                    run_id=run_id,
                    raw_response_status="no_source_backed_changes",
                )
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason="Legal matter summary enrichment patch was rejected",
                warnings=applied["warnings"],
                model_metadata={"raw_response_status": "invalid_patch"},
                patch_history=applied["patch_history"],
                source_signal_hints=applied["source_signal_hints"],
            )

        return self._complete_enrichment_summary(
            business_id=business_id,
            matter_id=matter_id,
            summary=summary,
            base_summary=base_summary,
            parsed=parsed,
            applied=applied,
            covered_manifest=covered_manifest,
            run_id=run_id,
        )

    def _complete_enrichment_summary(
        self,
        *,
        business_id: str,
        matter_id: str,
        summary: dict[str, Any],
        base_summary: dict[str, Any],
        parsed: dict[str, Any],
        applied: dict[str, Any],
        covered_manifest: dict[str, Any],
        run_id: str,
        raw_response_status: str | None = None,
    ) -> dict[str, Any] | None:
        model_metadata = {
            **parsed["model_metadata"],
            "ce_request_id": run_id,
            "base_summary_id": base_summary.get("summary_id"),
            "source_delta_hash": summary.get("source_delta_hash"),
            "legal_intelligence": self._legal_intelligence_metadata(
                classification=parsed.get("legal_intelligence_classification"),
                validation_result=parsed.get("legal_intelligence_validation"),
            ),
        }
        if raw_response_status:
            model_metadata["raw_response_status"] = raw_response_status
        completed = self.matter_ai_summary_repository.mark_completed(
            business_id=business_id,
            summary_id=summary["summary_id"],
            summary_sections=applied["summary_sections"],
            research_results=base_summary.get("research_results") or {},
            warnings=applied["warnings"],
            model_metadata=model_metadata,
            source_manifest=covered_manifest,
            change_log=applied["change_log"],
            patch_history=applied["patch_history"],
            source_signal_hints=applied["source_signal_hints"],
        )
        if completed:
            self.matter_ai_summary_repository.mark_superseded(
                business_id=business_id,
                summary_id=base_summary["summary_id"],
            )
            self.repository.mark_summary_enriched(business_id, matter_id, pending_count=0)
        return completed

    def _all_rejections_are_non_mutating_noops(self, patch_history: list[dict[str, Any]]) -> bool:
        allowed_reasons = {
            "patch operation is not a source-backed legal change",
            "patch operation is not a direct matter source-backed change",
            "source_refs patch requires a substantive accepted patch",
            "legal specificity guard rejected unsupported legal marker",
        }
        rejected = [item for item in patch_history if item.get("status") == "rejected"]
        return bool(rejected) and all(str(item.get("reason") or "") in allowed_reasons for item in rejected)

    def _apply_matter_summary_patch(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        base_summary: dict[str, Any],
        matter_source_packet: dict[str, Any],
        patch: dict[str, Any],
    ) -> dict[str, Any]:
        documents = self.document_repository.find_by_ids(
            business_id,
            list(
                dict.fromkeys(
                    [
                        *[str(item) for item in matter.get("linked_document_ids") or [] if item],
                        *self._uploaded_document_source_ids(patch),
                    ]
                )
            ),
        )
        resolver = MatterSourceRefResolver(
            documents_by_id={item["document_id"]: item for item in documents},
            allowed_refs=self._packet_source_refs(matter_source_packet),
        )
        applier = LegalMatterSummaryPatchApplier(source_ref_resolver=resolver)
        return applier.apply(base_summary=base_summary, patch=patch)

    def _legal_intelligence_classification_for_enrichment(
        self,
        *,
        matter: dict[str, Any],
        matter_source_packet: dict[str, Any],
    ):
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if not legal_intelligence:
            return None
        normalized_payload = {
            "matter": matter_source_packet.get("core_matter_facts") or matter,
            "source_quality": matter_source_packet.get("source_coverage") or {},
        }
        return legal_intelligence.classify_court_payload(
            matter=matter,
            normalized_payload=normalized_payload,
        )

    def _filter_legal_summary_enrichment_patch(
        self,
        *,
        business_id: str,
        matter_id: str,
        summary_id: str,
        classification,
        matter_source_packet: dict[str, Any],
        parsed: dict[str, Any],
    ):
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if not legal_intelligence:
            from models.verticals.legal import LegalSpecificityValidationResult

            return parsed["patch"], LegalSpecificityValidationResult(mode="observe", valid=True, action="pass")
        original_operations = list(parsed["patch"].get("patch_operations") or [])
        filtered_patch, validation_result = legal_intelligence.filter_enrichment_patch(
            patch=parsed["patch"],
            classification=classification,
            matter_source_packet=matter_source_packet,
            support_payload=parsed.get("artifact_outputs") or {},
        )
        if validation_result.rejected_patch_indices:
            warnings = list(filtered_patch.get("warnings") or [])
            warnings.append(
                {
                    "code": (
                        "LEGAL_INTELLIGENCE_NO_SAFE_PATCHES_APPLIED"
                        if not filtered_patch.get("patch_operations")
                        else "LEGAL_INTELLIGENCE_PATCHES_REJECTED"
                    ),
                    "message": "One or more enrichment patches were rejected by Legal specificity guards.",
                    "rejected_patch_indices": validation_result.rejected_patch_indices,
                }
            )
            filtered_patch["warnings"] = warnings
        legal_intelligence.record_observation(
            business_id=business_id,
            matter_id=matter_id,
            workflow="enrichment",
            summary_id=summary_id,
            classification=classification,
            validation_result=validation_result,
        )
        parsed["original_patch_operations"] = original_operations
        parsed["legal_intelligence_classification"] = classification
        parsed["legal_intelligence_validation"] = validation_result
        return filtered_patch, validation_result

    def _add_legal_intelligence_patch_rejections(
        self,
        *,
        applied: dict[str, Any],
        validation_result,
        original_patch_operations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if not getattr(validation_result, "rejected_patch_indices", None):
            return applied
        history = list(applied.get("patch_history") or [])
        for violation in validation_result.violations:
            operation = (
                original_patch_operations[violation.patch_index]
                if violation.patch_index is not None and violation.patch_index < len(original_patch_operations)
                else {}
            )
            history.append(
                {
                    "status": "rejected",
                    "reason": "legal specificity guard rejected unsupported legal marker",
                    "rule_id": violation.rule_id,
                    "marker": violation.marker,
                    "operation": operation,
                }
            )
        applied["patch_history"] = history
        applied["rejected_count"] = len([item for item in history if item.get("status") == "rejected"])
        warnings = list(applied.get("warnings") or [])
        warnings.extend(validation_result.warnings)
        applied["warnings"] = warnings
        return applied

    def _packet_source_refs(self, packet: dict[str, Any]) -> list[dict[str, Any] | str]:
        source_delta = packet.get("source_delta") if isinstance(packet, dict) else {}
        refs = source_delta.get("source_refs") if isinstance(source_delta, dict) else []
        return [ref for ref in refs or [] if isinstance(ref, (dict, str))]

    def _uploaded_document_source_ids(self, patch: dict[str, Any]) -> list[str]:
        ids: list[str] = []

        def collect(value: Any) -> None:
            if isinstance(value, dict):
                if value.get("type") == "uploaded_document" and value.get("source_id"):
                    ids.append(str(value["source_id"]))
                for nested in value.values():
                    collect(nested)
            elif isinstance(value, list):
                for nested in value:
                    collect(nested)

        collect(patch)
        return [source_id for source_id in dict.fromkeys(ids) if source_id]
