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
from services.verticals.legal.matters.summary.enrichment.current_status import (
    LegalMatterCurrentStatusProjector,
)
from services.verticals.legal.matters.summary.enrichment.patch_applier import (
    LegalMatterSummaryPatchApplier,
)
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract
from services.verticals.legal.policies.matter_summary_temporal_truth import apply_matter_summary_temporal_guard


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
        packet, _full_manifest, source_delta, covered_manifest = self._build_matter_source_context(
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
        schema_attempts: list[dict[str, Any]] = []
        try:
            parsed = self._extract_enrichment_patch_with_schema_retries(
                payload=payload,
                run_id=run_id,
                schema_attempts=schema_attempts,
            )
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
                artifact_outputs=parsed.get("artifact_outputs") or {},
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
            model_metadata: dict[str, Any] = {"raw_response_status": "invalid_schema"}
            if schema_attempts:
                model_metadata["schema_attempts"] = schema_attempts
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=str(exc),
                model_metadata=model_metadata,
            )

        if applied["rejected_count"] and not applied["accepted_count"] and parsed["patch"].get("patch_operations"):
            return self._complete_enrichment_summary(
                business_id=business_id,
                matter_id=matter_id,
                summary=summary,
                base_summary=base_summary,
                parsed=parsed,
                applied=applied,
                covered_manifest=covered_manifest,
                source_delta=source_delta,
                matter_source_packet=packet,
                run_id=run_id,
                raw_response_status="no_source_backed_changes",
            )

        return self._complete_enrichment_summary(
            business_id=business_id,
            matter_id=matter_id,
            summary=summary,
            base_summary=base_summary,
            parsed=parsed,
            applied=applied,
            covered_manifest=covered_manifest,
            source_delta=source_delta,
            matter_source_packet=packet,
            run_id=run_id,
        )

    def _extract_enrichment_patch_with_schema_retries(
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
                parsed = matter_ai_summary_patch_from_ce_response(ce_response)
            except ValueError as exc:
                last_error = exc
                schema_attempts.append(self._schema_attempt_metadata(ce_response, attempt=attempt, error=exc))
                if attempt < retry_attempts and self._is_retryable_enrichment_schema_error(exc, ce_response):
                    continue
                raise
            if schema_attempts:
                metadata = parsed.setdefault("model_metadata", {})
                metadata["schema_retry_count"] = len(schema_attempts)
                metadata["schema_attempts"] = schema_attempts
            return parsed
        raise last_error or ValueError("CE response did not include matter_ai_summary_patch")

    def _is_retryable_enrichment_schema_error(self, exc: ValueError, ce_response: dict[str, Any]) -> bool:
        reason = str(exc).lower()
        if "base_summary_id does not match" in reason:
            return False
        structured = ce_response.get("structured_data")
        status = str((structured or {}).get("status") if isinstance(structured, dict) else "").strip().lower()
        return (
            "matter_ai_summary_patch" in reason
            or "invalid json" in reason
            or "empty ce matter summary enrichment response" in reason
            or "non-object json" in reason
            or status == "failed"
        )

    def _schema_attempt_metadata(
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
        source_delta: dict[str, Any],
        matter_source_packet: dict[str, Any],
        run_id: str,
        raw_response_status: str | None = None,
    ) -> dict[str, Any] | None:
        source_manifest, coverage_warnings, remaining_delta_count = self._enrichment_completion_source_manifest(
            base_summary=base_summary,
            covered_manifest=covered_manifest,
            source_delta=source_delta,
            artifact_outputs=parsed.get("artifact_outputs") or {},
        )
        if coverage_warnings:
            applied["warnings"] = [*applied.get("warnings", []), *coverage_warnings]
        guarded_sections, temporal_warnings = apply_matter_summary_temporal_guard(
            summary_sections=applied["summary_sections"],
            matter_facts=matter_source_packet.get("core_matter_facts") or {},
        )
        applied["summary_sections"] = guarded_sections
        if temporal_warnings:
            applied["warnings"] = [*applied.get("warnings", []), *temporal_warnings]
        if remaining_delta_count and not applied.get("accepted_count"):
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason="Delta document evidence was not available for enrichment",
                warnings=applied["warnings"],
                model_metadata={"raw_response_status": "document_evidence_not_ready"},
                patch_history=applied["patch_history"],
                source_signal_hints=applied["source_signal_hints"],
            )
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
            source_manifest=source_manifest,
            change_log=applied["change_log"],
            patch_history=applied["patch_history"],
            source_signal_hints=applied["source_signal_hints"],
        )
        if completed:
            self.matter_ai_summary_repository.mark_superseded(
                business_id=business_id,
                summary_id=base_summary["summary_id"],
            )
            if remaining_delta_count:
                self.repository.mark_brief_source_delta(
                    business_id,
                    matter_id,
                    pending_count=remaining_delta_count,
                    status="refresh_available",
                )
            else:
                self.repository.mark_summary_enriched(business_id, matter_id, pending_count=0)
        return completed

    def _apply_matter_summary_patch(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        base_summary: dict[str, Any],
        matter_source_packet: dict[str, Any],
        patch: dict[str, Any],
        artifact_outputs: dict[str, Any] | None = None,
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
            allowed_refs=self._patch_allowed_source_refs(
                packet=matter_source_packet,
                artifact_outputs=artifact_outputs or {},
            ),
            require_allowed_refs=True,
        )
        applier = LegalMatterSummaryPatchApplier(source_ref_resolver=resolver)
        projected_status = LegalMatterCurrentStatusProjector().project(
            matter=matter,
            matter_source_packet=matter_source_packet,
        )
        system_operations = [projected_status] if projected_status else []
        return applier.apply(base_summary=base_summary, patch=patch, system_operations=system_operations)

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

    def _enrichment_completion_source_manifest(
        self,
        *,
        base_summary: dict[str, Any],
        covered_manifest: dict[str, Any],
        source_delta: dict[str, Any],
        artifact_outputs: dict[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
        """Return the manifest that was actually covered by enrichment.

        Packet metadata proves that a source exists. It does not prove that an
        uploaded document's text was retrieved. Only CE evidence chunks can mark
        a delta document as covered.
        """

        base_manifest = (
            base_summary.get("source_manifest")
            if isinstance(base_summary.get("source_manifest"), dict)
            else {}
        )
        manifest = self._copy_source_manifest(covered_manifest)
        evidence_document_ids = self._evidence_chunk_document_ids(artifact_outputs)
        delta_documents = {
            str(item.get("document_id")): item
            for item in source_delta.get("documents") or []
            if isinstance(item, dict) and item.get("document_id")
        }
        if not delta_documents:
            return manifest, [], self._remaining_delta_count_after_manifest(
                source_delta=source_delta,
                source_manifest=manifest,
            )

        base_documents = self._manifest_items_by_id(base_manifest.get("documents"))
        covered_documents = self._manifest_items_by_id(manifest.get("documents"))
        uncovered_document_ids: list[str] = []
        for document_id in sorted(delta_documents):
            if document_id in evidence_document_ids:
                continue
            uncovered_document_ids.append(document_id)
            if document_id in base_documents:
                covered_documents[document_id] = base_documents[document_id]
            else:
                covered_documents.pop(document_id, None)
        manifest["documents"] = sorted(
            covered_documents.values(),
            key=lambda item: str(item.get("source_id") or ""),
        )
        warnings = []
        if uncovered_document_ids:
            warnings.append(
                {
                    "code": "LEGAL_SUMMARY_DELTA_DOCUMENT_EVIDENCE_NOT_COVERED",
                    "message": (
                        "One or more delta documents were linked but no evidence chunks were returned for them, "
                        "so they remain pending for a future summary refresh."
                    ),
                    "document_ids": uncovered_document_ids,
                }
            )
        return manifest, warnings, self._remaining_delta_count_after_manifest(
            source_delta=source_delta,
            source_manifest=manifest,
        )

    def _remaining_delta_count_after_manifest(
        self,
        *,
        source_delta: dict[str, Any],
        source_manifest: dict[str, Any],
    ) -> int:
        remaining = 0
        documents_by_id = self._manifest_items_by_id(source_manifest.get("documents"))
        for item in source_delta.get("documents") or []:
            if not isinstance(item, dict) or not item.get("document_id"):
                continue
            manifest_item = documents_by_id.get(str(item["document_id"]))
            if not manifest_item or manifest_item.get("source_hash") != item.get("source_hash"):
                remaining += 1

        notes_by_id = self._manifest_items_by_id(source_manifest.get("notes"))
        for item in source_delta.get("lawyer_notes") or []:
            if not isinstance(item, dict) or not item.get("note_id"):
                continue
            manifest_item = notes_by_id.get(str(item["note_id"]))
            if not manifest_item or manifest_item.get("source_hash") != item.get("source_hash"):
                remaining += 1

        hearing_outcomes_by_id = self._manifest_items_by_id(source_manifest.get("hearing_outcomes"))
        for item in source_delta.get("hearing_outcomes") or []:
            if not isinstance(item, dict) or not item.get("outcome_id"):
                continue
            manifest_item = hearing_outcomes_by_id.get(str(item["outcome_id"]))
            if not manifest_item or manifest_item.get("source_hash") != item.get("source_hash"):
                remaining += 1

        court_snapshot = source_manifest.get("court_snapshot")
        for item in source_delta.get("court_snapshot_changes") or []:
            if not isinstance(item, dict) or not item.get("snapshot_id"):
                continue
            if (
                not isinstance(court_snapshot, dict)
                or court_snapshot.get("source_id") != item.get("snapshot_id")
                or court_snapshot.get("source_hash") != item.get("source_hash")
            ):
                remaining += 1 + len(item.get("change_signals") or [])

        removed_documents = self._manifest_items_by_id(source_manifest.get("documents"))
        removed_notes = self._manifest_items_by_id(source_manifest.get("notes"))
        removed_hearing_outcomes = self._manifest_items_by_id(source_manifest.get("hearing_outcomes"))
        for item in source_delta.get("removed_sources") or []:
            if not isinstance(item, dict) or not item.get("source_id"):
                continue
            source_id = str(item["source_id"])
            source_type = item.get("source_type")
            if source_type == "uploaded_document" and source_id in removed_documents:
                remaining += 1
            elif source_type == "lawyer_note" and source_id in removed_notes:
                remaining += 1
            elif source_type == "hearing_outcome" and source_id in removed_hearing_outcomes:
                remaining += 1
            elif source_type == "court_snapshot" and isinstance(court_snapshot, dict):
                remaining += 1
        return remaining

    def _copy_source_manifest(self, value: dict[str, Any]) -> dict[str, Any]:
        manifest = {
            "court_snapshot": dict(value["court_snapshot"])
            if isinstance(value.get("court_snapshot"), dict)
            else None,
            "documents": [
                dict(item) for item in value.get("documents") or [] if isinstance(item, dict)
            ],
            "notes": [
                dict(item) for item in value.get("notes") or [] if isinstance(item, dict)
            ],
            "hearing_outcomes": [
                dict(item) for item in value.get("hearing_outcomes") or [] if isinstance(item, dict)
            ],
        }
        if value.get("truncated_for_prompt"):
            manifest["truncated_for_prompt"] = value.get("truncated_for_prompt")
        if isinstance(value.get("omitted_counts"), dict):
            manifest["omitted_counts"] = value.get("omitted_counts")
        return manifest

    def _manifest_items_by_id(self, value: Any) -> dict[str, dict[str, Any]]:
        return {
            str(item.get("source_id")): dict(item)
            for item in value or []
            if isinstance(item, dict) and item.get("source_id")
        }

    def _patch_allowed_source_refs(
        self,
        *,
        packet: dict[str, Any],
        artifact_outputs: dict[str, Any],
    ) -> list[dict[str, Any] | str]:
        evidence_document_ids = self._evidence_chunk_document_ids(artifact_outputs)
        source_delta = packet.get("source_delta") if isinstance(packet, dict) else {}
        delta_document_ids = {
            str(item.get("document_id"))
            for item in source_delta.get("documents") or []
            if isinstance(item, dict) and item.get("document_id")
        }
        removed_document_ids = {
            str(item.get("source_id"))
            for item in source_delta.get("removed_sources") or []
            if isinstance(item, dict)
            and item.get("source_type") == "uploaded_document"
            and item.get("source_id")
        }
        allowed_refs: list[dict[str, Any] | str] = []
        for ref in self._packet_source_refs(packet):
            if not isinstance(ref, dict) or ref.get("type") != "uploaded_document":
                allowed_refs.append(ref)
                continue
            source_id = str(ref.get("source_id") or "")
            if source_id in removed_document_ids:
                allowed_refs.append(ref)
            elif source_id not in delta_document_ids or source_id in evidence_document_ids:
                allowed_refs.append(ref)
        allowed_refs.extend(self._evidence_chunk_source_refs(artifact_outputs))
        return allowed_refs

    def _evidence_chunk_source_refs(self, artifact_outputs: dict[str, Any]) -> list[dict[str, Any]]:
        refs: list[dict[str, Any]] = []
        for chunk in self._evidence_chunks_from_artifacts(artifact_outputs):
            document_id = self._chunk_document_id(chunk)
            if not document_id:
                continue
            ref: dict[str, Any] = {"type": "uploaded_document", "source_id": document_id}
            locator = chunk.get("chunk_id") or chunk.get("id") or chunk.get("locator")
            if locator:
                ref["locator"] = str(locator)
            refs.append(ref)
        return refs

    def _evidence_chunk_document_ids(self, artifact_outputs: dict[str, Any]) -> set[str]:
        return {
            document_id
            for chunk in self._evidence_chunks_from_artifacts(artifact_outputs)
            if (document_id := self._chunk_document_id(chunk))
        }

    def _evidence_chunks_from_artifacts(self, artifact_outputs: dict[str, Any]) -> list[dict[str, Any]]:
        raw = artifact_outputs.get("evidence_chunks") if isinstance(artifact_outputs, dict) else None
        chunks: list[dict[str, Any]] = []

        def collect(value: Any) -> None:
            if isinstance(value, list):
                for item in value:
                    collect(item)
                return
            if not isinstance(value, dict):
                return
            if self._chunk_document_id(value) or value.get("content") or value.get("excerpt") or value.get("text"):
                chunks.append(value)
                return
            for key in ("chunks", "results", "items", "data", "evidence_chunks"):
                if key in value:
                    collect(value[key])

        collect(raw)
        return chunks

    def _chunk_document_id(self, chunk: dict[str, Any]) -> str | None:
        candidates = [
            chunk.get("document_id"),
            chunk.get("source_document_id"),
            chunk.get("doc_id"),
        ]
        metadata = chunk.get("metadata") if isinstance(chunk.get("metadata"), dict) else {}
        candidates.extend(
            [
                metadata.get("document_id"),
                metadata.get("source_document_id"),
                metadata.get("doc_id"),
            ]
        )
        source_ref = chunk.get("source_ref")
        if isinstance(source_ref, dict) and source_ref.get("type") == "uploaded_document":
            candidates.append(source_ref.get("source_id"))
        for ref in chunk.get("source_refs") or []:
            if isinstance(ref, dict) and ref.get("type") == "uploaded_document":
                candidates.append(ref.get("source_id"))
        for candidate in candidates:
            value = str(candidate or "").strip()
            if value:
                return value
        return None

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
