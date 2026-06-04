"""Legal matter registry models.

Matter models own the lawyer-visible case profile, document linking contract,
and provider-safe matter response shape. Provider import drafts live separately.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from models.verticals.legal.common import LegalCaseLifecycleSignal
from models.verticals.legal.enums import CourtType, MatterStatus, MatterType, normalize_cnr_number
from models.verticals.legal.providers import LegalProviderWarning
from models.verticals.legal.validators import (
    _empty_string_to_none,
    _normalize_document_ids,
    _normalize_string_list,
    _normalize_tags,
    _trim_unique_document_ids,
    _trim_unique_string_list,
    _trim_unique_tags,
)


class LegalMatterDocumentRole(str, Enum):
    pleading = "pleading"
    order = "order"
    evidence = "evidence"
    correspondence = "correspondence"
    note = "note"
    other = "other"


class ClientRole(str, Enum):
    petitioner = "petitioner"
    respondent = "respondent"
    applicant = "applicant"
    complainant = "complainant"
    accused = "accused"
    appellant = "appellant"
    defendant = "defendant"
    claimant = "claimant"
    other = "other"


LegalRepresentationSide = Literal["petitioner", "respondent"]
LegalRepresentationSelectionMode = Literal["single", "multiple", "all_on_side"]
LegalRepresentationSource = Literal["court_record_selection", "manual"]
LegalRepresentationStatus = Literal["confirmed", "needs_review"]


class LegalMatterPartyRef(BaseModel):
    """Compact pointer to a party exactly as the court record listed it."""

    model_config = ConfigDict(str_strip_whitespace=True)

    party_ref: str = Field(min_length=1, max_length=80)
    side: LegalRepresentationSide
    ordinal: int = Field(ge=1, le=200)
    name: str = Field(min_length=1, max_length=600)
    source_party_key: str | None = Field(default=None, max_length=120)
    serial: str | None = Field(default=None, max_length=80)


class LegalRepresentationDisplay(BaseModel):
    """Display projection derived from representation context, not court truth."""

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    client_name: str = Field(min_length=1, max_length=200)
    client_role: ClientRole = ClientRole.petitioner
    opponent_name: str | None = Field(default=None, max_length=200)


class LegalMatterRepresentationContext(BaseModel):
    """Who this workspace represents inside a provider-backed Legal matter.

    Court parties remain provider facts. This object is lawyer/workspace state
    and is the source of truth for AI lensing on imported matters.
    """

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    source: LegalRepresentationSource = "court_record_selection"
    status: LegalRepresentationStatus = "confirmed"
    represented_side: LegalRepresentationSide
    selection_mode: LegalRepresentationSelectionMode
    represented_parties: list[LegalMatterPartyRef] = Field(default_factory=list, min_length=1, max_length=200)
    display: LegalRepresentationDisplay
    confirmed_at: datetime | None = None
    updated_at: datetime | None = None
    source_snapshot_id: str | None = Field(default=None, max_length=120)
    version: str = "legal_representation_context_v1"
    metadata: dict[str, Any] = Field(default_factory=dict)


class LegalMatterBase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    title: str = Field(min_length=1, max_length=240)
    matter_type: MatterType = MatterType.litigation
    status: MatterStatus = MatterStatus.active

    court_type: CourtType = CourtType.district_court
    court_name: str = Field(min_length=1, max_length=240)
    case_type: str | None = Field(default=None, max_length=160)
    case_type_full: str | None = Field(default=None, max_length=300)
    case_number: str | None = Field(default=None, max_length=120)
    cnr_number: str | None = Field(default=None, max_length=80)
    filing_number: str | None = Field(default=None, max_length=120)
    registration_number: str | None = Field(default=None, max_length=120)

    client_name: str = Field(min_length=1, max_length=200)
    client_role: ClientRole = ClientRole.petitioner
    opponent_name: str | None = Field(default=None, max_length=200)
    representation_context: LegalMatterRepresentationContext | None = None
    petitioners: list[str] = Field(default_factory=list, max_length=200)
    respondents: list[str] = Field(default_factory=list, max_length=200)
    advocates: list[str] = Field(default_factory=list, max_length=50)
    respondent_advocates: list[str] = Field(default_factory=list, max_length=50)

    next_date: date | None = None
    limitation_date: date | None = None
    filing_date: date | None = None
    registration_date: date | None = None
    decision_date: date | None = None
    first_hearing_date: date | None = None
    last_hearing_date: date | None = None
    provider_data_modified_at: datetime | None = None

    linked_project_id: str | None = Field(default=None, max_length=120)
    linked_document_ids: list[str] = Field(default_factory=list, max_length=100)

    practice_area: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=4000)
    tags: list[str] = Field(default_factory=list, max_length=24)
    district: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=80)
    judges: list[str] = Field(default_factory=list, max_length=24)

    _empty_string_to_none = field_validator(
        "case_type",
        "case_type_full",
        "case_number",
        "filing_number",
        "registration_number",
        "opponent_name",
        "linked_project_id",
        "practice_area",
        "notes",
        "district",
        "state",
        mode="before",
    )(_empty_string_to_none)
    _normalize_cnr_number = field_validator("cnr_number", mode="before")(normalize_cnr_number)
    _normalize_document_ids = field_validator("linked_document_ids", mode="before")(_normalize_document_ids)
    _trim_unique_document_ids = field_validator("linked_document_ids")(_trim_unique_document_ids)
    _normalize_petitioners = field_validator("petitioners", mode="before")(_normalize_string_list)
    _trim_unique_petitioners = field_validator("petitioners")(_trim_unique_string_list)
    _normalize_respondents = field_validator("respondents", mode="before")(_normalize_string_list)
    _trim_unique_respondents = field_validator("respondents")(_trim_unique_string_list)
    _normalize_advocates = field_validator("advocates", mode="before")(_normalize_string_list)
    _trim_unique_advocates = field_validator("advocates")(_trim_unique_string_list)
    _normalize_respondent_advocates = field_validator("respondent_advocates", mode="before")(_normalize_string_list)
    _trim_unique_respondent_advocates = field_validator("respondent_advocates")(_trim_unique_string_list)
    _normalize_judges = field_validator("judges", mode="before")(_normalize_string_list)
    _trim_unique_judges = field_validator("judges")(_trim_unique_string_list)
    _normalize_tags = field_validator("tags", mode="before")(_normalize_tags)
    _trim_unique_tags = field_validator("tags")(_trim_unique_tags)


class CreateLegalMatterRequest(LegalMatterBase):
    """Payload for creating a legal matter."""


class UpdateLegalMatterRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    title: str | None = Field(default=None, min_length=1, max_length=240)
    matter_type: MatterType | None = None
    status: MatterStatus | None = None

    court_type: CourtType | None = None
    court_name: str | None = Field(default=None, min_length=1, max_length=240)
    case_type: str | None = Field(default=None, max_length=160)
    case_number: str | None = Field(default=None, max_length=120)
    cnr_number: str | None = Field(default=None, max_length=80)
    filing_number: str | None = Field(default=None, max_length=120)

    client_name: str | None = Field(default=None, min_length=1, max_length=200)
    client_role: ClientRole | None = None
    opponent_name: str | None = Field(default=None, max_length=200)
    representation_context: LegalMatterRepresentationContext | None = None
    petitioners: list[str] | None = Field(default=None, max_length=200)
    respondents: list[str] | None = Field(default=None, max_length=200)

    next_date: date | None = None
    limitation_date: date | None = None
    filing_date: date | None = None

    linked_project_id: str | None = Field(default=None, max_length=120)
    linked_document_ids: list[str] | None = Field(default=None, max_length=100)

    practice_area: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=4000)
    tags: list[str] | None = Field(default=None, max_length=24)

    _empty_string_to_none = field_validator(
        "case_type",
        "case_number",
        "filing_number",
        "opponent_name",
        "linked_project_id",
        "practice_area",
        "notes",
        mode="before",
    )(_empty_string_to_none)
    _normalize_cnr_number = field_validator("cnr_number", mode="before")(normalize_cnr_number)
    _normalize_document_ids = field_validator("linked_document_ids", mode="before")(_normalize_document_ids)
    _trim_unique_document_ids = field_validator("linked_document_ids")(_trim_unique_document_ids)
    _normalize_petitioners = field_validator("petitioners", mode="before")(_normalize_string_list)
    _trim_unique_petitioners = field_validator("petitioners")(_trim_unique_string_list)
    _normalize_respondents = field_validator("respondents", mode="before")(_normalize_string_list)
    _trim_unique_respondents = field_validator("respondents")(_trim_unique_string_list)
    _normalize_tags = field_validator("tags", mode="before")(_normalize_tags)
    _trim_unique_tags = field_validator("tags")(_trim_unique_tags)


class LegalMatterDocumentLink(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    document_id: str = Field(min_length=1, max_length=120)
    role: LegalMatterDocumentRole = LegalMatterDocumentRole.other


def _normalize_document_links(value: Any) -> Any:
    if value is None:
        return []
    return value


def _trim_unique_document_links(
    value: list[LegalMatterDocumentLink] | None,
) -> list[LegalMatterDocumentLink]:
    seen: set[str] = set()
    links: list[LegalMatterDocumentLink] = []
    for link in value or []:
        document_id = link.document_id.strip()
        if document_id and document_id not in seen:
            seen.add(document_id)
            links.append(link)
    return links


class LegalMatterObligationSummary(BaseModel):
    """BS-owned matter-list summary of direction review and proof state."""

    confirmed: int = Field(default=0, ge=0)
    candidates: int = Field(default=0, ge=0)
    confirmed_past_due: int = Field(default=0, ge=0)
    candidate_past_suggested: int = Field(default=0, ge=0)
    proof_linked: int = Field(default=0, ge=0)


class LegalMatterPrimaryAction(BaseModel):
    """BS-owned matter-state action for the Legal matter detail page."""

    key: str
    label: str
    route: str | None = None
    query_params: dict[str, Any] | None = None
    target_tab: str | None = None
    disabled: bool = False
    reason: str | None = None


class LegalMatterResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    matter_id: str
    business_id: str
    title: str
    matter_type: str
    status: str

    court_type: str
    court_name: str
    case_type: str | None = None
    case_type_full: str | None = None
    case_number: str | None = None
    cnr_number: str | None = None
    filing_number: str | None = None
    registration_number: str | None = None

    client_name: str
    client_role: str
    opponent_name: str | None = None
    representation_context: LegalMatterRepresentationContext | None = None
    petitioners: list[str] = Field(default_factory=list)
    respondents: list[str] = Field(default_factory=list)
    advocates: list[str] = Field(default_factory=list)
    respondent_advocates: list[str] = Field(default_factory=list)

    next_date: str | None = None
    limitation_date: str | None = None
    filing_date: str | None = None
    registration_date: str | None = None
    decision_date: str | None = None
    first_hearing_date: str | None = None
    last_hearing_date: str | None = None
    provider_data_modified_at: datetime | None = None

    linked_project_id: str | None = None
    linked_document_ids: list[str] = Field(default_factory=list)
    linked_document_links: list[LegalMatterDocumentLink] = Field(default_factory=list)

    practice_area: str | None = None
    notes: str | None = None
    tags: list[str] = Field(default_factory=list)

    next_date_source: str | None = None
    last_verified_at: datetime | None = None
    import_snapshot_id: str | None = None
    import_provider: str | None = None
    provider: str | None = None
    imported_at: datetime | None = None
    last_synced_at: datetime | None = None
    last_sync_failed_at: datetime | None = None
    sync_status: str | None = None
    last_diffed_court_snapshot_id: str | None = None
    last_court_source_diff_base_snapshot_id: str | None = None
    last_court_source_diff_at: datetime | None = None
    last_court_source_diff_count: int = 0
    last_material_court_source_diff_count: int = 0
    pending_brief_update_source_count: int = 0
    last_intelligence_brief_refreshed_at: datetime | None = None
    brief_source_status: str = "clean"
    brief_source_checked_at: datetime | None = None
    last_refresh_snapshot_id: str | None = None
    trust_state: str | None = None
    unreviewed_change_signal_count: int = 0
    obligation_summary: LegalMatterObligationSummary | None = None
    primary_action: LegalMatterPrimaryAction | None = None
    summary_line: str | None = None
    latest_change_signal_at: datetime | None = None
    case_lifecycle: LegalCaseLifecycleSignal | None = None
    district: str | None = None
    state: str | None = None
    judges: list[str] = Field(default_factory=list)

    is_active: bool
    created_at: datetime
    updated_at: datetime


class LinkLegalMatterDocumentsRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    linked_document_ids: list[str] = Field(default_factory=list, max_length=100)
    linked_documents: list[LegalMatterDocumentLink] = Field(default_factory=list, max_length=100)

    _normalize_document_ids = field_validator("linked_document_ids", mode="before")(_normalize_document_ids)
    _trim_unique_document_ids = field_validator("linked_document_ids")(_trim_unique_document_ids)
    _normalize_document_links = field_validator("linked_documents", mode="before")(_normalize_document_links)
    _trim_unique_document_links = field_validator("linked_documents")(_trim_unique_document_links)

    def normalized_links(self) -> list[LegalMatterDocumentLink]:
        if self.linked_documents:
            return self.linked_documents
        return [
            LegalMatterDocumentLink(document_id=document_id, role=LegalMatterDocumentRole.other)
            for document_id in self.linked_document_ids
        ]


class LegalCourtRefreshSummary(BaseModel):
    """Deterministic one-line result of a lawyer-triggered court refresh."""

    headline: str = Field(min_length=1, max_length=240)
    material_changes: int = 0
    review_signal_count: int = 0
    last_checked: datetime | None = None
    fresh_as_of: datetime
    diff_base_snapshot_id: str | None = None
    fresh_snapshot_id: str | None = None


class LegalMatterCheckUpdatesResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    status: str = Field(default="ok", max_length=80)
    message: str | None = Field(default=None, max_length=300)
    checked_at: datetime
    matter: LegalMatterResponse
    snapshot_id: str | None = None
    created_timeline_count: int = 0
    created_obligation_count: int = 0
    created_change_signal_count: int = 0
    changed: bool = False
    source_diff_count: int = 0
    material_source_diff_count: int = 0
    quiet_source_diff_count: int = 0
    noise_filtered_count: int = 0
    diff_base_snapshot_id: str | None = None
    refresh_summary: LegalCourtRefreshSummary | None = None
    warnings: list[LegalProviderWarning] = Field(default_factory=list)
