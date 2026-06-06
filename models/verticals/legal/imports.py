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
    LegalOrderPdfStatus,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalTimelineImportance,
    normalize_cnr_number,
)
from models.verticals.legal.matter import (
    LegalMatterResponse,
    LegalRepresentationSelectionMode,
    LegalRepresentationSide,
)
from models.verticals.legal.providers import LegalProviderWarning
from models.verticals.legal.validators import (
    _normalize_document_ids,
    _normalize_string_list,
    _trim_optional_text,
    _trim_unique_document_ids,
    _trim_unique_string_list,
)


class LegalCourtRecordFacts(BaseModel):
    """Lean eCourts truth contract for UI display, import, and sync.

    This model is intentionally smaller than the provider payload. A field belongs
    here only when the normalizer has a source-backed, court-consistent rule for
    it. Ambiguous provider material stays in raw/evidence layers where AI and QA
    can inspect it without turning it into a lawyer-facing fact.
    """

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    cnr_number: str = Field(default="", max_length=80)
    case_status: str = Field(default="", max_length=120)
    case_status_label: str | None = Field(default=None, max_length=160)
    petitioners: list[str] = Field(default_factory=list)
    respondents: list[str] = Field(default_factory=list)
    case_type: str = Field(default="", max_length=160)
    case_type_label: str | None = Field(default=None, max_length=300)
    court_name: str | None = Field(default=None, max_length=240)
    court_code: str = Field(default="", max_length=80)
    filing_number: str = Field(default="", max_length=120)
    registration_date: str = Field(default="", max_length=40)
    registration_number: str | None = Field(default=None, max_length=120)
    case_number: str | None = Field(default=None, max_length=120)
    filing_date: str | None = Field(default=None, max_length=40)
    first_hearing_date: str | None = Field(default=None, max_length=40)
    last_hearing_date: str | None = Field(default=None, max_length=40)
    decision_date: str | None = Field(default=None, max_length=40)
    next_date: str | None = Field(default=None, max_length=40)
    provider_data_modified_at: datetime | None = None
    advocates: list[str] = Field(default_factory=list)
    judges: list[str] = Field(default_factory=list)
    title: str | None = Field(default=None, max_length=300)
    # Import workflow metadata, not court-reported facts.
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)
    raw_snapshot_id: str | None = Field(default=None, max_length=120)
    trust_state: LegalProviderTrustState = LegalProviderTrustState.provider_verified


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


class LegalCourtSnapshot(BaseModel):
    """Provider evidence snapshot for import and refresh workflows.

    `normalized_payload` is deliberately lean and UI-safe. `raw_payload` is the
    court source evidence used for future raw-vs-raw refresh diffing. Hash and
    retention metadata let us keep active matter storage bounded without losing
    the audit trail needed to understand what changed.
    """

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource
    provider_request_id: str | None = Field(default=None, max_length=160)
    request_kind: str = Field(min_length=1, max_length=120)
    request_hash: str | None = Field(default=None, max_length=160)
    normalized_payload: dict[str, Any] = Field(default_factory=dict)
    source_index: dict[str, Any] = Field(default_factory=dict)
    raw_payload: dict[str, Any] | list[Any] | None = None
    raw_payload_hash: str | None = None
    source_view_version: str | None = None
    source_view_hash: str | None = None
    source_diff_summary: dict[str, Any] = Field(default_factory=dict)
    retention_state: str | None = None
    expires_at: datetime | None = None
    compacted_at: datetime | None = None
    warnings: list[LegalProviderWarning] = Field(default_factory=list)
    created_at: datetime
    redacted: bool = True
    stored: bool = False


class ImportLegalMatterPreviewRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    cnr_number: str = Field(min_length=16, max_length=16)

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


class LegalMatterImportPartyOption(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    party_ref: str = Field(min_length=1, max_length=80)
    ordinal: int = Field(ge=1, le=200)
    name: str = Field(min_length=1, max_length=600)
    serial: str | None = Field(default=None, max_length=80)


class LegalMatterImportPartySelectionOptions(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    petitioners: list[LegalMatterImportPartyOption] = Field(default_factory=list)
    respondents: list[LegalMatterImportPartyOption] = Field(default_factory=list)
    recommended_side: LegalRepresentationSide | None = None
    warnings: list[str] = Field(default_factory=list, max_length=8)


class LegalMatterRepresentationSelectionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    represented_side: LegalRepresentationSide
    selected_party_refs: list[str] = Field(min_length=1, max_length=200)
    selection_mode: LegalRepresentationSelectionMode

    _normalize_selected_party_refs = field_validator("selected_party_refs", mode="before")(_normalize_string_list)
    _trim_unique_selected_party_refs = field_validator("selected_party_refs")(_trim_unique_string_list)


class ConfirmLegalMatterImportRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=120)
    representation: LegalMatterRepresentationSelectionRequest


class LegalMatterImportPreviewResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    status: Literal["ready"] = "ready"
    snapshot_id: str
    snapshot_expires_at: datetime
    provider: LegalProviderSource
    checked_at: datetime
    court_record_facts: LegalCourtRecordFacts
    party_selection_options: LegalMatterImportPartySelectionOptions = Field(
        default_factory=LegalMatterImportPartySelectionOptions
    )
    timeline_events: list[LegalTimelineEventDraft] = Field(default_factory=list)
    orders: list[LegalCourtOrderDraft] = Field(default_factory=list)
    obligation_candidates: list[LegalObligationCandidateDraft] = Field(default_factory=list)
    change_signals: list[LegalChangeSignalDraft] = Field(default_factory=list)
    warnings: list[LegalProviderWarning] = Field(default_factory=list)


class LegalMatterImportRefreshResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    status: Literal[
        "refreshing",
        "observed_case_detail",
        "refresh_timeout",
        "not_found_after_refresh",
        "provider_unavailable",
    ]
    cnr_number: str
    provider: LegalProviderSource
    message: str = Field(min_length=1, max_length=300)
    checked_at: datetime
    retry_after_seconds: int = Field(default=10, ge=1, le=60)
    max_wait_seconds: int = Field(default=600, ge=10, le=600)
    refresh_snapshot_id: str | None = None
    candidate: LegalMatterImportCandidate | None = None
    warnings: list[LegalProviderWarning] = Field(default_factory=list)


class LegalMatterImportConfirmResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    matter_id: str
    snapshot_id: str
    matter: LegalMatterResponse
    created_new_matter: bool = False
    timeline_count: int
    obligation_count: int
    change_signal_count: int


class LegalMatterSourceSnapshotWarning(BaseModel):
    """Browser-safe warning for source inspection.

    Provider warning fields can include raw-path or parser-field hints that are
    useful in backend logs, but not meaningful to lawyers. The source drawer only
    needs the user-readable warning message and broad trust state.
    """

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    code: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=500)
    trust_state: LegalProviderTrustState = LegalProviderTrustState.cannot_determine


class LegalMatterSourceSnapshotResponse(BaseModel):
    """Browser-safe projection of a retained provider snapshot.

    Raw payloads, source indexes, provider transport, and quality diagnostics stay
    in storage/corpus tooling. UI receives only readable court facts, friendly
    source labels, warnings, and order display records.
    """

    model_config = ConfigDict(use_enum_values=True)

    provider_label: str
    source_check_label: str
    expires_at: datetime | None = None
    warnings: list[LegalMatterSourceSnapshotWarning] = Field(default_factory=list)
    display_summary: dict[str, Any] = Field(default_factory=dict)
    orders: list[dict[str, Any]] = Field(default_factory=list)
