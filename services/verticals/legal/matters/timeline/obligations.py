"""Legal matter obligations workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from models.verticals.legal import ReviewState
from services.verticals.legal.matters.support.dependencies import *


def _truncate_at_word_boundary(value: Any, max_length: int) -> str | None:
    """Keep lawyer-facing action labels compact without cutting mid-word."""
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) <= max_length:
        return text
    if max_length <= 3:
        return text[:max_length]
    candidate = text[: max_length - 3].rstrip()
    boundary = candidate.rfind(" ")
    if boundary > 0:
        candidate = candidate[:boundary].rstrip()
    return f"{candidate}..." if candidate else text[:max_length]


def _review_updates_for_obligation(
    *,
    current: dict[str, Any],
    review_status: str | None,
    reviewed_by: str,
    description: str | None,
    review_note: str | None,
    lifecycle_status: str | None,
) -> dict[str, Any]:
    """Build the workflow-state changes for an obligation review."""
    now = datetime.now(timezone.utc)
    updates: dict[str, Any] = {"updated_at": now}
    if lifecycle_status:
        updates["lifecycle_status"] = lifecycle_status
    if review_note is not None:
        updates["review_note"] = review_note
    if description and review_status != "edited":
        updates["description"] = description

    if review_status is None:
        return updates
    if review_status == "verified":
        updates.update(
            {
                "status": "accepted",
                "review_status": "verified",
                "review_state": ReviewState.CONFIRMED.value,
                "trust_state": "user_verified",
                "reviewed_at": now,
                "reviewed_by": reviewed_by,
            }
        )
        return updates
    if review_status == "dismissed":
        updates.update(
            {
                "status": "dismissed",
                "review_status": "dismissed",
                "review_state": ReviewState.DISMISSED.value,
                "trust_state": "user_verified",
                "reviewed_at": now,
                "reviewed_by": reviewed_by,
            }
        )
        return updates
    if review_status == "edited":
        review_metadata = dict(current.get("review_metadata") or {})
        review_metadata.setdefault("original_description", current.get("description"))
        review_metadata.setdefault("original_ai_text", current.get("description"))
        review_metadata.setdefault("original_lawyer_action", current.get("lawyer_action"))
        provenance = dict(current.get("provenance") or {})
        metadata = dict(provenance.get("metadata") or {})
        metadata.setdefault("original_description", current.get("description"))
        metadata.setdefault("original_ai_text", current.get("description"))
        metadata.setdefault("original_lawyer_action", current.get("lawyer_action"))
        provenance["metadata"] = metadata
        updates.update(
            {
                "description": description,
                "lawyer_action": _truncate_at_word_boundary(description, 80),
                "status": "accepted",
                "review_status": "edited",
                "review_state": ReviewState.USER_MODIFIED.value,
                "trust_state": "user_verified",
                "provenance": provenance,
                "review_metadata": {
                    **review_metadata,
                    "edited_at": now,
                    "edited_by": reviewed_by,
                },
                "reviewed_at": now,
                "reviewed_by": reviewed_by,
            }
        )
        return updates

    updates.update(
        {
            "status": "needs_review",
            "review_status": "cannot_determine",
            "review_state": ReviewState.CONFIRMED.value,
            "trust_state": "cannot_determine",
            "confidence_label": LegalConfidenceLabel.cannot_determine.value,
            "reviewed_at": now,
            "reviewed_by": reviewed_by,
        }
    )
    return updates


def _restore_updates_for_obligation(*, restored_by: str) -> dict[str, Any]:
    """Build the workflow-state changes for restoring a dismissed obligation."""
    now = datetime.now(timezone.utc)
    return {
        "status": "needs_review",
        "review_status": LegalObligationReviewStatus.unreviewed.value,
        "review_state": ReviewState.AI_SUGGESTED.value,
        "trust_state": "ai_extracted_needs_review",
        "restored_at": now,
        "restored_by": restored_by,
        "updated_at": now,
    }


class LegalMatterObligationsMixin:
    """Internal workflow slice mixed into LegalMatterService."""

    def list_obligations(
        self,
        business_id: str,
        matter_id: str,
        *,
        include_dismissed: bool = False,
        review_status: str | None = None,
        lifecycle_status: str | None = None,
        source_type: str | None = None,
        limit: int | None = 500,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        self._ensure_matter_exists(business_id, matter_id)
        return self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
            include_dismissed=include_dismissed,
            review_status=review_status,
            lifecycle_status=lifecycle_status,
            source_type=source_type,
            limit=limit,
            offset=offset,
        )

    def count_obligations(
        self,
        business_id: str,
        matter_id: str,
        *,
        include_dismissed: bool = False,
        review_status: str | None = None,
        lifecycle_status: str | None = None,
        source_type: str | None = None,
    ) -> int:
        self._ensure_matter_exists(business_id, matter_id)
        return self.action_repository.count_by_matter(
            business_id=business_id,
            matter_id=matter_id,
            include_dismissed=include_dismissed,
            review_status=review_status,
            lifecycle_status=lifecycle_status,
            source_type=source_type,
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
        current_action = self.action_repository.find_active_action(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
        )
        if not current_action:
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        updates = _review_updates_for_obligation(
            current=current_action,
            review_status=payload.normalized_review_status(),
            reviewed_by=reviewed_by,
            description=payload.description,
            review_note=payload.review_note,
            lifecycle_status=(str(payload.lifecycle_status) if payload.lifecycle_status else None),
        )
        action = self.action_repository.update_action_fields(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
            updates=updates,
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
        current_action = self.action_repository.find_active_action(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
        )
        if not current_action or current_action.get("review_status") != "dismissed":
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Dismissed legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        action = self.action_repository.update_action_fields(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
            updates=_restore_updates_for_obligation(restored_by=restored_by),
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
        missing_links = [document_id for document_id in proof_document_ids if document_id not in linked_document_ids]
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
        self._record_matter_document_sources(business_id=business_id, matter=matter)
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
            (obligation for obligation in obligations if obligation.get("action_id") == action_id),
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
            proof_status=self._proof_status_for_documents(business_id, proof_document_ids),
        )
        if not obligation:
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        matter = self.repository.find_by_id(business_id, matter_id)
        if matter:
            self._record_matter_document_sources(business_id=business_id, matter=matter)
        return obligation

    def _proof_status_for_documents(self, business_id: str, document_ids: list[str]) -> str:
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
