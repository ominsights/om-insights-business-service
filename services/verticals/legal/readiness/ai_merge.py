"""Legal readiness ai merge workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.readiness.dependencies import *


class LegalReadinessAiMergeMixin:
    """Internal workflow slice mixed into LegalReadinessService."""

    def create_augmented_packet(
        self,
        base_packet: dict[str, Any],
        result: AIReadinessAugmentationResult,
        *,
        generated_by: str,
        run_id: str,
        model_name: str | None,
    ) -> dict[str, Any]:
        """Create a new packet version with AI sections merged after deterministic sections."""

        now = datetime.now(timezone.utc)
        ai_sections = [
            self._ai_section_from_candidate(
                section, run_id=run_id, model_name=model_name, now=now
            )
            for section in result.sections
        ]
        deterministic_sections = [
            section
            for section in base_packet.get("sections") or []
            if section.get("section_key") not in AI_READINESS_SECTION_KEYS
        ]
        warnings = list(
            dict.fromkeys(
                [
                    *(base_packet.get("warnings") or []),
                    *(
                        section_warning
                        for section in ai_sections
                        for section_warning in section.warnings
                    ),
                ]
            )
        )
        if result.degraded_reason and result.degraded_reason not in warnings:
            warnings.append(result.degraded_reason)
        step_trace = list(base_packet.get("step_trace") or [])
        step_trace.append(
            {
                "step": "ai_readiness_augmentation",
                "duration_ms": int((result.token_usage or {}).get("latency_ms") or 0),
                "status": "failed" if result.status == "failed" else "ok",
            }
        )
        model_metadata = dict(base_packet.get("model_metadata") or {})
        model_metadata.update(
            {
                "ce_invoked": True,
                "mcp_invoked": True,
                "mode": "readiness_augmentation_v1",
                "ai_sections_included": bool(ai_sections),
                "degradation_level": result.degradation_level,
                "degraded_reason": result.degraded_reason,
                "tool_slug": "legal_readiness_augmentation",
                "source_model": model_name,
                "token_usage": result.token_usage,
                "coverage_estimate": result.coverage_estimate,
            }
        )

        packet = {
            **base_packet,
            "packet_id": str(uuid4()),
            "generated_at": now,
            "generated_by": generated_by,
            "status": (
                "partial"
                if result.degradation_level in {"partial", "full"}
                else "completed"
            ),
            "sections": [
                *deterministic_sections,
                *[section.model_dump(mode="json") for section in ai_sections],
            ],
            "warnings": warnings,
            "ai_sections": "included" if ai_sections else "degraded",
            "step_trace": step_trace,
            "degradation_level": result.degradation_level,
            "degraded_sections": list(result.degraded_sections or []),
            "degraded_reason": result.degraded_reason,
            "ai_sections_included": bool(ai_sections),
            "model_metadata": model_metadata,
            "latency_ms": int(base_packet.get("latency_ms") or 0),
            "created_at": now,
        }
        return self.readiness_repository.create(packet)

    def _ai_section_from_candidate(
        self,
        candidate: AIReadinessSectionCandidate,
        *,
        run_id: str,
        model_name: str | None,
        now: datetime,
    ) -> LegalReadinessSection:
        warnings = list(candidate.warnings)
        warnings.extend(
            [f"Cannot determine: {item}" for item in candidate.cannot_determine]
        )
        warnings.extend([f"Assumption: {item}" for item in candidate.assumptions])
        return LegalReadinessSection(
            section_key=candidate.section_key,
            title=candidate.title,
            content=candidate.content,
            items=candidate.items,
            source_refs=list(dict.fromkeys(candidate.source_refs)),
            trust_state=candidate.trust_state,
            review_state=ReviewState.AI_SUGGESTED,
            provenance=ContentProvenance(
                source_type="ai_enhanced",
                confidence=candidate.confidence,
                source_snapshot_id=None,
                source_document_ids=list(dict.fromkeys(candidate.source_document_ids))
                or None,
                source_refs=list(dict.fromkeys(candidate.source_refs)) or None,
                extraction_run_id=run_id,
                tool_slug="legal_readiness_augmentation",
                source_model=model_name,
                prompt_version="legal_readiness_augmentation.v1",
                extracted_at=now,
                metadata={
                    "section_key": candidate.section_key,
                    "assumptions": candidate.assumptions,
                    "cannot_determine": candidate.cannot_determine,
                },
            ),
            warnings=list(dict.fromkeys(warnings)),
        )

    def _source_list_section(
        self, source_list: list[dict[str, Any]]
    ) -> LegalReadinessSection:
        has_provider_source = any(
            source.get("provider") in {"ecourts_india", "indian_kanoon"}
            for source in source_list
        )
        trust_state = (
            "provider_verified"
            if has_provider_source
            else "user_verified" if source_list else "cannot_determine"
        )
        return LegalReadinessSection(
            section_key="source_list",
            title="Source list",
            content=f"{len(source_list)} source references.",
            items=source_list,
            source_refs=[source["source_ref"] for source in source_list],
            trust_state=trust_state,
            warnings=[],
        )
