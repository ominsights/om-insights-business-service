"""Response-defaulting helpers for legal action ledger persistence."""

from __future__ import annotations

from typing import Any

from models.verticals.legal import (
    LegalActionLedgerItemResponse,
    LegalConfidenceLabel,
    LegalObligationLifecycleStatus,
    LegalObligationRelevance,
    LegalObligationReviewStatus,
    LegalProofStatus,
)
from repositories.verticals.legal.common._helpers import (
    _default_provenance,
    _review_state_from_provenance,
)


class LegalActionLedgerSerializationMixin:
    """Convert Mongo action ledger rows into the repository's public documents."""

    def _to_response_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        response.setdefault(
            "provenance",
            _default_provenance(
                source_type=("provider_import" if response.get("source_snapshot_id") else "user_manual"),
                snapshot_id=response.get("source_snapshot_id"),
                source_document_ids=[
                    document_id for document_id in [response.get("source_document_id")] if document_id
                ],
                source_refs=([response["source_ref"]] if response.get("source_ref") else None),
                confidence=("cannot_determine" if response.get("trust_state") == "cannot_determine" else None),
            ),
        )
        response.setdefault("review_state", _review_state_from_provenance(response.get("provenance")))
        response.setdefault("review_status", LegalObligationReviewStatus.unreviewed.value)
        response.setdefault("lifecycle_status", LegalObligationLifecycleStatus.open.value)
        response.setdefault(
            "proof_status",
            self._proof_status_for(response.get("proof_document_ids") or []),
        )
        response.setdefault("relevance", LegalObligationRelevance.unknown.value)
        response.setdefault("confidence_label", self._confidence_label_for(response))
        return LegalActionLedgerItemResponse.model_validate(response).model_dump(mode="json")

    def _proof_status_for(self, proof_document_ids: list[str]) -> str:
        return LegalProofStatus.proof_linked.value if proof_document_ids else LegalProofStatus.no_proof.value

    def _confidence_label_for(self, action_doc: dict[str, Any]) -> str:
        if action_doc.get("review_status") == LegalObligationReviewStatus.cannot_determine.value:
            return LegalConfidenceLabel.cannot_determine.value
        confidence = action_doc.get("confidence")
        try:
            numeric_confidence = float(confidence)
        except (TypeError, ValueError):
            provenance = action_doc.get("provenance") or {}
            if provenance.get("confidence") == "cannot_determine":
                return LegalConfidenceLabel.cannot_determine.value
            return LegalConfidenceLabel.candidate.value
        if numeric_confidence < 0.6:
            return LegalConfidenceLabel.cannot_determine.value
        if numeric_confidence < 0.75:
            return LegalConfidenceLabel.needs_careful_review.value
        return LegalConfidenceLabel.candidate.value
