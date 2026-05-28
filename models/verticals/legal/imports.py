"""Legal provider import models.

These DTOs describe eCourts import previews, refreshes, snapshots, and confirm
responses. They are separate from the matter registry because provider payloads
are evidence inputs, not lawyer-owned matter state.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from models.verticals.legal.enums import (
    CourtType,
    LegalOrderPdfStatus,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalTimelineImportance,
    normalize_cnr_number,
)
from models.verticals.legal.matter import ClientRole, CreateLegalMatterRequest, LegalMatterResponse
from models.verticals.legal.providers import LegalProviderWarning
from models.verticals.legal.validators import (
    _normalize_document_ids,
    _normalize_string_list,
    _trim_optional_text,
    _trim_unique_document_ids,
    _trim_unique_string_list,
)


class LegalMatterImportDraft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource
    provider_request_id: str | None = Field(default=None, max_length=160)
    cnr_number: str | None = Field(default=None, max_length=80)
    court_type: CourtType = CourtType.other
    court_name: str | None = Field(default=None, max_length=240)
    case_type: str | None = Field(default=None, max_length=160)
    case_type_full: str | None = Field(
        default=None,
        max_length=300,
        description="Full case type with statute reference, e.g. 'CODE OF CIVIL PROCEDURE, 1908 (HB) - 96'",
    )
    case_number: str | None = Field(default=None, max_length=120)
    filing_number: str | None = Field(default=None, max_length=120)
    registration_number: str | None = Field(default=None, max_length=120)
    status: str | None = Field(default=None, max_length=120)
    stage: str | None = Field(default=None, max_length=180)
    current_purpose: str | None = Field(default=None, max_length=180)
    title: str | None = Field(default=None, max_length=300)
    petitioners: list[str] = Field(default_factory=list)
    respondents: list[str] = Field(default_factory=list)
    advocates: list[str] = Field(default_factory=list)
    respondent_advocates: list[str] = Field(default_factory=list, description="Opponent's counsel names")
    acts_sections: list[str] = Field(default_factory=list)
    next_date: str | None = Field(default=None, max_length=40)
    filing_date: str | None = Field(default=None, max_length=40)
    registration_date: str | None = Field(default=None, max_length=40)
    decision_date: str | None = Field(default=None, max_length=40, description="Date of final decision/disposal")
    first_hearing_date: str | None = Field(default=None, max_length=40)
    last_hearing_date: str | None = Field(default=None, max_length=40)
    last_business_text: str | None = Field(default=None, max_length=2000)
    provider_data_modified_at: datetime | None = None
    # Rich metadata from provider
    disposal_type: str | None = Field(
        default=None,
        max_length=200,
        description="How the case was disposed, e.g. 'DISMISSED FOR DEFAULT'",
    )
    contested_status: str | None = Field(default=None, max_length=80, description="CONTESTED or UNCONTESTED")
    case_duration_days: int | None = Field(default=None, ge=0, description="Total days from filing to disposal")
    filing_to_first_hearing_days: int | None = Field(
        default=None,
        ge=0,
        description="Days between filing and first hearing when provider supplies it",
    )
    hearing_count: int | None = Field(default=None, ge=0, description="Total number of hearings")
    order_count: int | None = Field(default=None, ge=0)
    district: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=80)
    judges: list[str] = Field(default_factory=list, description="Current/last presiding judge(s)")
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)
    raw_snapshot_id: str | None = Field(default=None, max_length=120)
    trust_state: LegalProviderTrustState = LegalProviderTrustState.ai_extracted_needs_review


class LegalTimelineEventDraft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource
    event_type: str = Field(min_length=1, max_length=80)
    event_date: str | None = Field(default=None, max_length=40)
    title: str = Field(min_length=1, max_length=240)
    description: str | None = Field(default=None, max_length=2000)
    business_text: str | None = Field(
        default=None,
        max_length=2000,
        description="Raw court business/proceeding text for this date",
    )
    court_officer: str | None = Field(
        default=None,
        max_length=240,
        description="Judge/court officer shown for this proceeding row",
    )
    next_purpose: str | None = Field(default=None, max_length=180)
    next_hearing_date: str | None = Field(default=None, max_length=40, description="Next date given at this hearing")
    source_type: str = Field(default="court_data", max_length=80)
    source_ref: str | None = Field(default=None, max_length=240)
    source_raw_path: str | None = Field(default=None, max_length=500)
    source_raw_paths: list[str] = Field(default_factory=list, max_length=12)
    source_raw_keys: list[str] = Field(default_factory=list, max_length=40)
    source_value_excerpt: str | None = Field(default=None, max_length=1000)
    source_order_id: str | None = Field(default=None, max_length=160)
    source_order_ids: list[str] = Field(default_factory=list, max_length=20)
    linked_document_id: str | None = Field(default=None, max_length=120)
    linked_document_ids: list[str] = Field(default_factory=list, max_length=20)
    importance: LegalTimelineImportance = LegalTimelineImportance.normal
    context_reasons: list[str] = Field(default_factory=list, max_length=12)
    hearing_note: str | None = Field(default=None, max_length=1000)
    note_document_ids: list[str] = Field(default_factory=list, max_length=20)
    note_directions: list[str] = Field(default_factory=list, max_length=10)
    note_updated_at: datetime | None = None
    note_updated_by: str | None = Field(default=None, max_length=120)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    review_status: str = Field(default="unreviewed", max_length=80)
    trust_state: LegalProviderTrustState = LegalProviderTrustState.ai_extracted_needs_review
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)

    _normalize_source_order_ids = field_validator("source_order_ids", mode="before")(_normalize_string_list)
    _trim_unique_source_order_ids = field_validator("source_order_ids")(_trim_unique_string_list)
    _normalize_source_raw_paths = field_validator("source_raw_paths", mode="before")(_normalize_string_list)
    _trim_unique_source_raw_paths = field_validator("source_raw_paths")(_trim_unique_string_list)
    _normalize_source_raw_keys = field_validator("source_raw_keys", mode="before")(_normalize_string_list)
    _trim_unique_source_raw_keys = field_validator("source_raw_keys")(_trim_unique_string_list)
    _normalize_linked_document_ids = field_validator("linked_document_ids", mode="before")(_normalize_document_ids)
    _trim_unique_linked_document_ids = field_validator("linked_document_ids")(_trim_unique_document_ids)
    _normalize_context_reasons = field_validator("context_reasons", mode="before")(_normalize_string_list)
    _trim_unique_context_reasons = field_validator("context_reasons")(_trim_unique_string_list)
    _normalize_note_document_ids = field_validator("note_document_ids", mode="before")(_normalize_document_ids)
    _trim_unique_note_document_ids = field_validator("note_document_ids")(_trim_unique_document_ids)
    _normalize_note_directions = field_validator("note_directions", mode="before")(_normalize_string_list)
    _trim_unique_note_directions = field_validator("note_directions")(_trim_unique_string_list)

    @field_validator("source_value_excerpt", mode="before")
    @classmethod
    def _trim_source_value_excerpt(cls, value: Any) -> str | None:
        return _trim_optional_text(value, max_length=1000)


class LegalCourtOrderDraft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource
    order_id: str | None = Field(default=None, max_length=160)
    order_date: str | None = Field(default=None, max_length=40)
    title: str | None = Field(default=None, max_length=240)
    filename: str | None = Field(default=None, max_length=240)
    order_url: str | None = Field(default=None, max_length=2000)
    pdf_status: LegalOrderPdfStatus = LegalOrderPdfStatus.pending
    document_id: str | None = Field(default=None, max_length=120)
    download_attempted_at: datetime | None = None
    download_error: str | None = Field(default=None, max_length=300)
    text_available: bool = False
    text_excerpt: str | None = Field(default=None, max_length=2000)
    markdown_available: bool = False
    source_ref: str | None = Field(default=None, max_length=240)
    source_raw_path: str | None = Field(default=None, max_length=500)
    source_raw_paths: list[str] = Field(default_factory=list, max_length=12)
    source_raw_keys: list[str] = Field(default_factory=list, max_length=40)
    source_value_excerpt: str | None = Field(default=None, max_length=1000)
    trust_state: LegalProviderTrustState = LegalProviderTrustState.ai_extracted_needs_review
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)

    _normalize_source_raw_paths = field_validator("source_raw_paths", mode="before")(_normalize_string_list)
    _trim_unique_source_raw_paths = field_validator("source_raw_paths")(_trim_unique_string_list)
    _normalize_source_raw_keys = field_validator("source_raw_keys", mode="before")(_normalize_string_list)
    _trim_unique_source_raw_keys = field_validator("source_raw_keys")(_trim_unique_string_list)

    @field_validator("text_excerpt", mode="before")
    @classmethod
    def _trim_text_excerpt(cls, value: Any) -> str | None:
        return _trim_optional_text(value, max_length=2000)

    @field_validator("source_value_excerpt", mode="before")
    @classmethod
    def _trim_source_value_excerpt(cls, value: Any) -> str | None:
        return _trim_optional_text(value, max_length=1000)

    @model_validator(mode="after")
    def _default_pdf_status(self):
        if (
            not self.order_url
            and not self.filename
            and self.pdf_status
            in {
                LegalOrderPdfStatus.pending,
                LegalOrderPdfStatus.downloading,
            }
        ):
            self.pdf_status = LegalOrderPdfStatus.unavailable
        return self


class LegalObligationCandidateDraft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource
    description: str = Field(min_length=1, max_length=1000)
    responsible_party: str | None = Field(default=None, max_length=160)
    due_date: str | None = Field(default=None, max_length=40)
    source_order_id: str | None = Field(default=None, max_length=160)
    source_order_url: str | None = Field(default=None, max_length=2000)
    source_order_filename: str | None = Field(default=None, max_length=240)
    source_order_pdf_status: LegalOrderPdfStatus = LegalOrderPdfStatus.unavailable
    source_order_document_id: str | None = Field(default=None, max_length=120)
    source_order_download_attempted_at: datetime | None = None
    source_order_download_error: str | None = Field(default=None, max_length=300)
    source_ref: str | None = Field(default=None, max_length=240)
    proof_required: str | None = Field(default=None, max_length=500)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    review_status: str = Field(default="unreviewed", max_length=80)
    trust_state: LegalProviderTrustState = LegalProviderTrustState.cannot_determine
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)


class LegalChangeSignalDraft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource
    change_kind: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=240)
    description: str | None = Field(default=None, max_length=1000)
    detected_at: datetime
    source_type: str = Field(default="provider", max_length=80)
    source_ref: str | None = Field(default=None, max_length=240)
    previous_value: Any | None = None
    new_value: Any | None = None
    trust_state: LegalProviderTrustState = LegalProviderTrustState.ai_extracted_needs_review
    severity: str = Field(default="medium", max_length=20)
    urgency: str = Field(default="informational", max_length=40)
    materiality_score: int = Field(default=50, ge=0, le=100)
    reason_codes: list[str] = Field(default_factory=list, max_length=12)
    action_hint: str | None = Field(default=None, max_length=400)
    review_by: str | None = Field(default=None, max_length=40)
    source_refs: list[str] = Field(default_factory=list, max_length=20)
    resolution_key: str | None = Field(default=None, max_length=300)
    is_new_since_last_review: bool = True

    _normalize_reason_codes = field_validator("reason_codes", mode="before")(_normalize_string_list)
    _trim_unique_reason_codes = field_validator("reason_codes")(_trim_unique_string_list)
    _normalize_source_refs = field_validator("source_refs", mode="before")(_normalize_string_list)
    _trim_unique_source_refs = field_validator("source_refs")(_trim_unique_string_list)


class LegalCourtImportSnapshot(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource
    provider_request_id: str | None = Field(default=None, max_length=160)
    request_kind: str = Field(min_length=1, max_length=120)
    request_hash: str | None = Field(default=None, max_length=160)
    normalized_payload: dict[str, Any] = Field(default_factory=dict)
    source_index: dict[str, Any] = Field(default_factory=dict)
    raw_payload: dict[str, Any] | list[Any] | None = None
    warnings: list[LegalProviderWarning] = Field(default_factory=list)
    created_at: datetime
    redacted: bool = True
    stored: bool = False


class ImportLegalMatterPreviewRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    cnr_number: str = Field(min_length=8, max_length=32)

    _normalize_cnr_number = field_validator("cnr_number", mode="before")(normalize_cnr_number)


class LegalMatterImportCandidate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    cnr_number: str | None = Field(default=None, max_length=32)
    title: str | None = Field(default=None, max_length=240)
    court_name: str | None = Field(default=None, max_length=240)
    court_code: str | None = Field(default=None, max_length=80)
    case_type: str | None = Field(default=None, max_length=120)
    case_number: str | None = Field(default=None, max_length=120)
    status: str | None = Field(default=None, max_length=120)
    next_hearing_date: str | None = Field(default=None, max_length=80)
    filing_date: str | None = Field(default=None, max_length=80)
    registration_number: str | None = Field(default=None, max_length=120)
    petitioners: list[str] = Field(default_factory=list)
    respondents: list[str] = Field(default_factory=list)
    judges: list[str] = Field(default_factory=list)


class ConfirmLegalMatterImportRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    snapshot_id: str = Field(min_length=1, max_length=120)
    matter: CreateLegalMatterRequest | None = None
    client_role: ClientRole | None = None

    @model_validator(mode="after")
    def _require_client_role_for_auto_confirm(self):
        if self.matter is None and self.client_role is None:
            raise ValueError("client_role is required when confirming an imported matter")
        return self


class LegalMatterImportPreviewResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    status: Literal["ready"] = "ready"
    snapshot_id: str
    snapshot_expires_at: datetime
    provider: LegalProviderSource
    matter: LegalMatterImportDraft
    timeline_events: list[LegalTimelineEventDraft] = Field(default_factory=list)
    orders: list[LegalCourtOrderDraft] = Field(default_factory=list)
    obligation_candidates: list[LegalObligationCandidateDraft] = Field(default_factory=list)
    change_signals: list[LegalChangeSignalDraft] = Field(default_factory=list)
    warnings: list[LegalProviderWarning] = Field(default_factory=list)
    court_context: dict[str, Any] = Field(default_factory=dict)
    alternate_identifiers: list[dict[str, Any]] = Field(default_factory=list)
    legal_provisions: list[dict[str, Any]] = Field(default_factory=list)
    parties: list[dict[str, Any]] = Field(default_factory=list)
    procedural_signals: list[dict[str, Any]] = Field(default_factory=list)
    monetary_direction_hints: list[dict[str, Any]] = Field(default_factory=list)
    applications: list[dict[str, Any]] = Field(default_factory=list)
    process_events: list[dict[str, Any]] = Field(default_factory=list)
    notices: list[dict[str, Any]] = Field(default_factory=list)
    filed_documents: list[dict[str, Any]] = Field(default_factory=list)
    registry_defects: list[dict[str, Any]] = Field(default_factory=list)
    criminal_context: dict[str, Any] = Field(default_factory=dict)
    connected_matters: list[dict[str, Any]] = Field(default_factory=list)
    lower_court_context: list[dict[str, Any]] = Field(default_factory=list)
    caveats: list[dict[str, Any]] = Field(default_factory=list)
    cause_list_entries: list[dict[str, Any]] = Field(default_factory=list)
    provider_analysis: dict[str, Any] = Field(default_factory=dict)
    provider_transport: dict[str, Any] = Field(default_factory=dict)
    quality: dict[str, Any] = Field(default_factory=dict)
    source_index: dict[str, Any] = Field(default_factory=dict)


class LegalMatterImportRefreshResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    status: Literal["refreshing", "refresh_timeout", "not_found_after_refresh", "provider_unavailable"]
    cnr_number: str
    provider: LegalProviderSource
    message: str = Field(min_length=1, max_length=300)
    checked_at: datetime
    retry_after_seconds: int = Field(default=10, ge=1, le=60)
    max_wait_seconds: int = Field(default=30, ge=10, le=120)
    refresh_snapshot_id: str | None = None
    candidate: LegalMatterImportCandidate | None = None
    warnings: list[LegalProviderWarning] = Field(default_factory=list)


class LegalMatterImportConfirmResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    matter_id: str
    snapshot_id: str
    matter: LegalMatterResponse
    timeline_count: int
    obligation_count: int
    change_signal_count: int


class LegalMatterSourceSnapshotResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    snapshot_id: str
    matter_id: str | None = None
    provider: str
    provider_request_id: str | None = None
    request_kind: str
    request_hash: str | None = None
    status: str
    redacted: bool = True
    stored: bool = True
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    raw_snapshot_id: str | None = None
    retained_until: datetime | None = None
    warnings: list[LegalProviderWarning] = Field(default_factory=list)
    source_refs: list[dict[str, Any]] = Field(default_factory=list)
    source_index: dict[str, Any] = Field(default_factory=dict)
    normalized_payload: dict[str, Any] = Field(default_factory=dict)
    raw_payload: dict[str, Any] | list[Any] | None = None
