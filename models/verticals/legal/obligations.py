"""Legal obligation and action-ledger models.

Obligation DTOs own extracted duties, lawyer review decisions, proof links, and
action-ledger response shape for matter readiness.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from models.core.provenance import ContentProvenance
from models.verticals.legal.common import LegalSourceCoverage
from models.verticals.legal.enums import (
    LegalConfidenceLabel,
    LegalObligationLifecycleStatus,
    LegalObligationRelevance,
    LegalObligationReviewDecision,
    LegalObligationReviewStatus,
    LegalProofStatus,
    ReviewState,
)
from models.verticals.legal.validators import _normalize_document_ids, _trim_unique_document_ids


class ReviewLegalObligationRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    decision: LegalObligationReviewDecision | None = None
    review_status: LegalObligationReviewStatus | LegalObligationReviewDecision | None = None
    lifecycle_status: LegalObligationLifecycleStatus | None = None
    description: str | None = Field(default=None, max_length=1000)
    review_note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _validate_review_payload(self):
        status_value = self.review_status or self.decision
        if status_value is None and self.lifecycle_status is None and not (self.description or "").strip():
            raise ValueError("decision, review_status, lifecycle_status, or description is required")
        if (
            self._review_value(status_value) == LegalObligationReviewDecision.edited.value
            and not (self.description or "").strip()
        ):
            raise ValueError("description is required when review_status is edited")
        return self

    def normalized_review_status(self) -> str | None:
        value = self.review_status or self.decision
        if value is None:
            return None
        review_value = self._review_value(value)
        if review_value == LegalObligationReviewDecision.accept.value:
            return LegalObligationReviewStatus.verified.value
        if review_value == LegalObligationReviewDecision.dismiss.value:
            return LegalObligationReviewStatus.dismissed.value
        return review_value

    def _review_value(
        self,
        value: LegalObligationReviewDecision | LegalObligationReviewStatus | str | None,
    ) -> str:
        return (
            value.value
            if isinstance(value, (LegalObligationReviewDecision, LegalObligationReviewStatus))
            else str(value or "")
        )


class RequestLegalObligationReviewRunRequest(BaseModel):
    """Request a matter-level source review for obligation candidates."""

    model_config = ConfigDict(str_strip_whitespace=True)

    idempotency_key: str | None = Field(default=None, max_length=200)
    force_rerun: bool = Field(
        default=False,
        description="Force a new source-review run even if the matter source packet has not changed.",
    )


class LegalObligationReviewRunResponse(BaseModel):
    """Browser-facing status for one matter-level obligation review run."""

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    run_id: str
    status: Literal["pending", "queued", "started", "completed", "partial", "failed", "superseded", "skipped"]
    message: str | None = None
    workflow_kind: str = "legal_matter_obligation_review"
    source_packet_hash: str | None = None
    source_scope_key: str | None = None
    source_coverage: dict[str, Any] = Field(default_factory=dict)
    candidates_produced: int = 0
    candidates_created: int = 0
    candidates_updated: int = 0
    candidates_linked_to_existing: int = 0
    candidates_downgraded: int = 0
    candidates_rejected: int = 0
    degradation_level: Literal["none", "partial", "full"] = "none"
    degraded_reason: str | None = None
    queued_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    can_review_sources: bool = True
    notice: dict[str, Any] | None = None


class LinkLegalObligationProofDocumentsRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    proof_document_ids: list[str] = Field(default_factory=list, max_length=100)

    _normalize_document_ids = field_validator("proof_document_ids", mode="before")(_normalize_document_ids)
    _trim_unique_document_ids = field_validator("proof_document_ids")(_trim_unique_document_ids)


class LegalActionLedgerItemResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    action_id: str
    matter_id: str
    business_id: str
    action_type: str
    description: str
    lawyer_action: str | None = None
    obligation_kind: str | None = None
    responsible_party: str | None = None
    owner_user_id: str | None = None
    due_date: str | None = None
    priority: str
    status: str
    source_event_id: str | None = None
    source_order_id: str | None = None
    source_document_id: str | None = None
    source_order_pdf_status: str | None = None
    source_order_document_id: str | None = None
    source_order_download_attempted_at: datetime | None = None
    source_order_download_error: str | None = None
    source_snapshot_id: str | None = None
    source_ref: str | None = None
    source_refs: list[Any] = Field(default_factory=list)
    source_labels: list[dict[str, Any]] = Field(default_factory=list)
    source_document_ids: list[str] = Field(default_factory=list)
    source_event_ids: list[str] = Field(default_factory=list)
    source_snapshot_ids: list[str] = Field(default_factory=list)
    obligation_group_key: str | None = None
    source_signature_key: str | None = None
    source_packet_hash: str | None = None
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None
    last_seen_run_id: str | None = None
    supersedes_action_id: str | None = None
    superseded_by_action_id: str | None = None
    duplicate_of_action_id: str | None = None
    proof_required: str | None = None
    proof_document_ids: list[str] = Field(default_factory=list)
    confidence: float | None = None
    review_status: LegalObligationReviewStatus = LegalObligationReviewStatus.unreviewed
    lifecycle_status: LegalObligationLifecycleStatus = LegalObligationLifecycleStatus.open
    proof_status: LegalProofStatus = LegalProofStatus.no_proof
    relevance: LegalObligationRelevance = LegalObligationRelevance.unknown
    confidence_label: LegalConfidenceLabel = LegalConfidenceLabel.candidate
    source_coverage: LegalSourceCoverage | None = None
    condition: str | None = None
    reasoning_summary: str | None = None
    urgency_reason: str | None = None
    non_compliance_risk: str | None = None
    appears_repeated: bool | None = None
    likely_already_addressed: bool | None = None
    is_obligation: bool | None = None
    review_state: ReviewState = ReviewState.CONFIRMED
    trust_state: str
    provenance: ContentProvenance | None = None
    client_safe_summary: str | None = None
    review_metadata: dict[str, Any] = Field(default_factory=dict)
    reviewed_at: datetime | None = None
    reviewed_by: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
