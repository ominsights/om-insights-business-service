"""Legal matter obligations workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *


class LegalMatterObligationsMixin:
    """Internal workflow slice mixed into LegalMatterService."""

    def list_obligations(
        self,
        business_id: str,
        matter_id: str,
        *,
        include_dismissed: bool = False,
    ) -> list[dict[str, Any]]:
        self._ensure_matter_exists(business_id, matter_id)
        return self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
            include_dismissed=include_dismissed,
        )

    def review_obligation(
        self,
        business_id: str,
        matter_id: str,
        action_id: str,
        payload: ReviewLegalObligationRequest,
        *,
        reviewed_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        action = self.action_repository.review_action(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
            review_status=payload.normalized_review_status(),
            reviewed_by=reviewed_by,
            description=payload.description,
            review_note=payload.review_note,
            lifecycle_status=(
                str(payload.lifecycle_status) if payload.lifecycle_status else None
            ),
        )
        if not action:
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        provenance = action.get("provenance") or {}
        logger.info(
            "Legal AI candidate reviewed",
            component="LegalMatterService",
            operation="candidate_reviewed",
            business_id=business_id,
            matter_id=matter_id,
            run_id=provenance.get("extraction_run_id"),
            candidate_id=action_id,
            review_state=action.get("review_state"),
            user_id=reviewed_by,
        )
        return action

    def restore_obligation(
        self,
        business_id: str,
        matter_id: str,
        action_id: str,
        *,
        restored_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        action = self.action_repository.restore_dismissed_action(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
            restored_by=restored_by,
        )
        if not action:
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Dismissed legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        return action

    def link_obligation_proof_documents(
        self,
        business_id: str,
        matter_id: str,
        action_id: str,
        payload: LinkLegalObligationProofDocumentsRequest,
        *,
        reviewed_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        matter = self._get_matter_or_raise(business_id, matter_id)
        linked_document_ids = set(matter.get("linked_document_ids") or [])
        proof_document_ids = payload.proof_document_ids
        missing_links = [
            document_id
            for document_id in proof_document_ids
            if document_id not in linked_document_ids
        ]
        if missing_links:
            raise LegalProviderError(
                code="LEGAL_PROOF_DOCUMENT_NOT_LINKED",
                message="Proof documents must be linked to this matter first",
                provider="legal",
                status_code=400,
            )
        self._validate_documents_for_matter_link(business_id, proof_document_ids)
        proof_status = self._proof_status_for_documents(business_id, proof_document_ids)
        obligation = self.action_repository.update_proof_documents(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
            proof_document_ids=proof_document_ids,
            reviewed_by=reviewed_by,
            proof_status=proof_status,
        )
        if not obligation:
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        return obligation

    def unlink_obligation_proof_document(
        self,
        business_id: str,
        matter_id: str,
        action_id: str,
        document_id: str,
        *,
        reviewed_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        current = next(
            (
                obligation
                for obligation in obligations
                if obligation.get("action_id") == action_id
            ),
            None,
        )
        if not current:
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        proof_document_ids = [
            proof_document_id
            for proof_document_id in current.get("proof_document_ids") or []
            if proof_document_id != document_id
        ]
        obligation = self.action_repository.update_proof_documents(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
            proof_document_ids=proof_document_ids,
            reviewed_by=reviewed_by,
            proof_status=self._proof_status_for_documents(
                business_id, proof_document_ids
            ),
        )
        if not obligation:
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        return obligation

    def _proof_status_for_documents(
        self, business_id: str, document_ids: list[str]
    ) -> str:
        if not document_ids:
            return LegalProofStatus.no_proof.value
        for document_id in document_ids:
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document or str(document.get("status") or "").lower() not in {
                "processed",
                "completed",
            }:
                return LegalProofStatus.proof_linked_unprocessed.value
        return LegalProofStatus.proof_linked.value
