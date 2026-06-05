"""Validate and normalize matter-level obligation review candidates."""

from __future__ import annotations

from typing import Any

from models.verticals.legal import LegalConfidenceLabel, LegalObligationReviewStatus
from models.verticals.legal.fingerprints import stable_hash
from services.verticals.legal.matters.ai_extraction.validator import LegalAIExtractionValidator, ValidationOutcome
from services.verticals.legal.matters.source_context.source_ref_resolver import MatterSourceRefResolver


class LegalMatterObligationReviewValidator:
    """Validate AI candidates against the exact source packet BS sent."""

    def __init__(self):
        self.base_validator = LegalAIExtractionValidator()

    def normalize_and_validate(
        self,
        candidate: dict[str, Any],
        *,
        matter: dict[str, Any],
        allowed_refs: list[dict[str, Any]],
        documents_by_id: dict[str, dict[str, Any]],
        run_id: str,
        source_packet_hash: str,
        model_name: str | None,
    ) -> tuple[dict[str, Any] | None, str, bool]:
        resolver = MatterSourceRefResolver(
            documents_by_id=documents_by_id,
            allowed_refs=allowed_refs,
            require_allowed_refs=True,
        )
        canonical_refs = [
            resolved
            for ref in self._source_refs(candidate)
            if (resolved := resolver.canonicalize(ref))
        ]
        if not canonical_refs:
            return None, "source_ref_not_in_packet", False
        source_document_ids = self._source_document_ids(candidate, canonical_refs)
        provenance_source_refs = [self._source_ref_key(ref) for ref in canonical_refs]
        normalized = {
            "action_type": "court_direction",
            "description": str(candidate.get("description") or "").strip(),
            "lawyer_action": self._trim(candidate.get("lawyer_action"), 120),
            "obligation_kind": candidate.get("obligation_kind") or "other",
            "responsible_party": candidate.get("responsible_party"),
            "due_date": candidate.get("due_date"),
            "priority": "high" if candidate.get("priority") == "high" else "normal",
            "status": "needs_review",
            "source_document_id": source_document_ids[0] if source_document_ids else None,
            "source_document_ids": source_document_ids,
            "source_ref": self._source_ref_label(canonical_refs[0]),
            "source_refs": canonical_refs,
            "source_labels": [
                {
                    "label": ref.get("label"),
                    "type": ref.get("type"),
                    "source_id": ref.get("source_id"),
                    "locator": ref.get("locator"),
                    "url": ref.get("url"),
                }
                for ref in canonical_refs
            ],
            "proof_required": candidate.get("proof_required"),
            "proof_document_ids": [],
            "confidence": self._confidence(candidate.get("confidence")),
            "condition": self._trim(candidate.get("condition"), 300),
            "reasoning_summary": self._trim(candidate.get("reasoning_summary"), 500),
            "urgency_reason": self._trim(candidate.get("urgency_reason"), 300),
            "non_compliance_risk": self._trim(candidate.get("non_compliance_risk"), 300),
            "appears_repeated": candidate.get("appears_repeated"),
            "likely_already_addressed": candidate.get("likely_already_addressed"),
            "is_obligation": candidate.get("is_obligation"),
            "review_status": LegalObligationReviewStatus.unreviewed.value,
            "lifecycle_status": "open",
            "proof_status": "no_proof",
            "relevance": candidate.get("relevance") or "unknown",
            "confidence_label": LegalConfidenceLabel.candidate.value,
            "trust_state": "ai_extracted_needs_review",
            "review_metadata": {
                "extraction_run_id": run_id,
                "due_date_basis": candidate.get("due_date_basis"),
                "possible_supersession_of": candidate.get("possible_supersession_of"),
            },
            "source_packet_hash": source_packet_hash,
            "last_seen_run_id": run_id,
            "obligation_group_key": self._obligation_group_key(candidate, matter=matter),
            "source_signature_key": stable_hash(canonical_refs),
            "provenance": {
                "source_type": "ai_extracted",
                "confidence": "high",
                "source_snapshot_id": None,
                "source_document_ids": source_document_ids,
                "source_refs": provenance_source_refs,
                "extraction_run_id": run_id,
                "tool_slug": "legal_matter_obligation_extraction",
                "source_model": model_name,
                "prompt_version": "legal_matter_obligation_extraction_v1",
                "metadata": {
                    "source_packet_hash": source_packet_hash,
                    "brief_orientation_used_as_evidence": False,
                    "condition": candidate.get("condition"),
                    "reasoning_summary": candidate.get("reasoning_summary"),
                },
            },
        }
        validation = self.base_validator.validate_obligation(
            normalized,
            matter_linked_doc_ids=source_document_ids or list(documents_by_id),
            require_source_documents=False,
        )
        if validation.outcome == ValidationOutcome.REJECTED:
            return None, validation.reason, False
        downgraded = validation.outcome == ValidationOutcome.DOWNGRADED
        normalized = dict(validation.candidate)
        if downgraded:
            normalized["review_status"] = LegalObligationReviewStatus.cannot_determine.value
            normalized["trust_state"] = "cannot_determine"
            normalized["confidence_label"] = LegalConfidenceLabel.cannot_determine.value
            normalized.setdefault("review_metadata", {})["downgrade_reason"] = validation.reason
        return normalized, validation.reason, downgraded

    def _source_refs(self, candidate: dict[str, Any]) -> list[Any]:
        refs = candidate.get("source_refs") or candidate.get("source_ref") or []
        return refs if isinstance(refs, list) else [refs]

    def _source_document_ids(self, candidate: dict[str, Any], refs: list[dict[str, Any]]) -> list[str]:
        source_ids = candidate.get("source_document_ids") or candidate.get("source_document_id") or []
        if isinstance(source_ids, str):
            source_ids = [source_ids]
        ref_doc_ids = [ref["source_id"] for ref in refs if ref.get("type") == "uploaded_document"]
        return list(dict.fromkeys([str(item).strip() for item in [*source_ids, *ref_doc_ids] if str(item).strip()]))

    def _source_ref_label(self, ref: dict[str, Any]) -> str:
        label = ref.get("label") or ref.get("title")
        locator = ref.get("locator")
        return " ".join(str(part) for part in [label, locator] if part).strip() or f"{ref['type']}:{ref['source_id']}"

    def _source_ref_key(self, ref: dict[str, Any]) -> str:
        return ":".join(
            str(part)
            for part in [ref.get("type"), ref.get("source_id"), ref.get("locator")]
            if part
        )

    def _confidence(self, value: Any) -> float:
        try:
            return max(0.0, min(float(value), 1.0))
        except (TypeError, ValueError):
            return 0.6

    def _trim(self, value: Any, limit: int) -> str | None:
        text = str(value or "").strip()
        return text[:limit].rstrip() if text else None

    def _obligation_group_key(self, candidate: dict[str, Any], *, matter: dict[str, Any]) -> str:
        return stable_hash(
            {
                "matter_id": matter.get("matter_id"),
                "description": str(candidate.get("description") or "").strip().lower(),
                "responsible_party": str(candidate.get("responsible_party") or "").strip().lower(),
                "due_date": candidate.get("due_date"),
                "kind": candidate.get("obligation_kind"),
            }
        )
