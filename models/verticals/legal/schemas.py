"""Pydantic models for the Legal vertical matter registry."""

from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from models.provenance import ContentProvenance

# ── Canonical court status classification ──────────────────────────
# One source of truth for determining whether a court case status
# indicates the case is closed (disposed/decided/closed).  Any code
# that needs this check MUST use this helper instead of inlining
# keyword matching, so future keyword additions are always consistent.

_DISPOSED_KEYWORDS = (
    "disposed",
    "closed",
    "decided",
    "dismissed",
    "decreed",
    "withdrawn",
    "compromised",
    "settled",
    "abated",
    "transferred",
    "rejected",
    "allowed",
    "infructuous",
    "acquitted",
    "convicted",
    "award passed",
    "plaint rejected",
    "plaint returned",
    "proceedings stopped",
    "discharged",
)
_STAY_NEGATED_KEYWORDS = (
    "stay vacated",
    "vacated stay",
    "stay refused",
    "stay rejected",
    "stay dismissed",
    "stay application dismissed",
    "stay petition dismissed",
    "stay application rejected",
    "stay petition rejected",
    "stay expired",
    "stay lapsed",
    "stay not granted",
)
_STAYED_KEYWORDS = (
    "stayed",
    "stay granted",
    "stay allowed",
    "stay is allowed",
    "interim stay",
    "stay order",
    "stay",
)


def _normalized_status_text(status: str | None) -> str:
    return " ".join(
        str(status or "").replace("_", " ").replace("-", " ").strip().lower().split()
    )


def is_disposed_court_status(status: str | None) -> bool:
    """Return True if *status* indicates the case is no longer active (disposed/closed/decided)."""
    normalized = _normalized_status_text(status)
    if _has_negated_stay_status(normalized):
        return False
    if _has_stayed_status(normalized):
        return False
    return _has_disposed_status(normalized)


def normalize_court_status(status: str | None) -> str:
    """Map a raw court status string to a canonical MatterStatus value."""
    normalized = _normalized_status_text(status)
    if _has_negated_stay_status(normalized):
        return "active"
    if _has_stayed_status(normalized):
        return "stayed"
    if _has_disposed_status(normalized):
        return "disposed"
    return "active"


def _has_negated_stay_status(normalized: str) -> bool:
    return any(keyword in normalized for keyword in _STAY_NEGATED_KEYWORDS)


def _has_stayed_status(normalized: str) -> bool:
    return any(keyword in normalized for keyword in _STAYED_KEYWORDS)


def _has_disposed_status(normalized: str) -> bool:
    return any(keyword in normalized for keyword in _DISPOSED_KEYWORDS)


def normalize_cnr_number(value: str | None) -> str | None:
    """Normalize CNR values for duplicate detection and project idempotency."""
    normalized = "".join(str(value or "").split()).upper()
    return normalized or None


class MatterType(str, Enum):
    litigation = "litigation"
    advisory = "advisory"
    transactional = "transactional"
    arbitration = "arbitration"


class MatterStatus(str, Enum):
    active = "active"
    disposed = "disposed"
    stayed = "stayed"
    inactive_over_limit = "inactive_over_limit"


LegalCaseLifecycleState = Literal[
    "active",
    "disposed",
    "stayed",
    "abated",
    "transferred",
    "unknown",
]
LegalDispositionKind = Literal[
    "default_dismissal",
    "merits_dismissal",
    "decreed",
    "allowed",
    "withdrawn",
    "compromised",
    "abated",
    "transferred",
    "rejected",
    "infructuous",
    "acquitted",
    "convicted",
    "discharged",
    "other",
]
LegalCaseLifecycleUrgency = Literal["normal", "watch", "critical"]
LegalCaseLifecycleConfidence = Literal["high", "medium", "cannot_determine"]
LegalCaseLifecycleDeadlineStatus = Literal["upcoming", "expired", "unknown"]


class LegalCaseLifecycleSignal(BaseModel):
    """Source-backed matter lifecycle signal for UI and future CE context."""

    model_config = ConfigDict(str_strip_whitespace=True)

    state: LegalCaseLifecycleState
    disposition_kind: LegalDispositionKind | None = None
    event_date: str | None = Field(default=None, max_length=40)
    deadline_date: str | None = Field(default=None, max_length=40)
    deadline_status: LegalCaseLifecycleDeadlineStatus | None = None
    next_action: str = Field(min_length=1, max_length=300)
    urgency: LegalCaseLifecycleUrgency = "normal"
    confidence: LegalCaseLifecycleConfidence = "cannot_determine"
    source_refs: list[str] = Field(default_factory=list, max_length=20)


class CourtType(str, Enum):
    supreme_court = "supreme_court"
    high_court = "high_court"
    district_court = "district_court"
    tribunal = "tribunal"
    consumer_forum = "consumer_forum"
    nclt = "nclt"
    arbitration = "arbitration"
    other = "other"


class LegalProviderSource(str, Enum):
    ecourts_india = "ecourts_india"
    indian_kanoon = "indian_kanoon"
    manual = "manual"


class LegalProviderTrustState(str, Enum):
    provider_verified = "provider_verified"
    user_verified = "user_verified"
    verified = "verified"
    ai_extracted_needs_review = "ai_extracted_needs_review"
    cannot_determine = "cannot_determine"
    conflicting_sources = "conflicting_sources"
    manual = "manual"


class LegalObligationReviewDecision(str, Enum):
    accept = "accept"
    dismiss = "dismiss"
    verified = "verified"
    dismissed = "dismissed"
    edited = "edited"
    cannot_determine = "cannot_determine"


class LegalSourceType(str, Enum):
    matter_field = "matter_field"
    court_order = "court_order"
    timeline_event = "timeline_event"
    change_signal = "change_signal"
    uploaded_document = "uploaded_document"
    obligation = "obligation"
    authority = "authority"


class LegalReadinessStatus(str, Enum):
    completed = "completed"
    partial = "partial"
    failed = "failed"


class LegalOrderPdfStatus(str, Enum):
    pending = "pending"
    downloading = "downloading"
    downloaded = "downloaded"
    unavailable = "unavailable"
    failed = "failed"


class LegalObligationReviewStatus(str, Enum):
    unreviewed = "unreviewed"
    verified = "verified"
    edited = "edited"
    dismissed = "dismissed"
    cannot_determine = "cannot_determine"


class LegalObligationLifecycleStatus(str, Enum):
    open = "open"
    in_progress = "in_progress"
    completed = "completed"
    superseded = "superseded"


class LegalProofStatus(str, Enum):
    no_proof = "no_proof"
    proof_linked = "proof_linked"
    proof_linked_unprocessed = "proof_linked_unprocessed"


class LegalObligationRelevance(str, Enum):
    our_side = "our_side"
    opponent_side = "opponent_side"
    both = "both"
    unknown = "unknown"


class LegalConfidenceLabel(str, Enum):
    candidate = "candidate"
    needs_careful_review = "needs_careful_review"
    cannot_determine = "cannot_determine"


class LegalTimelineImportance(str, Enum):
    normal = "normal"
    important = "important"
    critical = "critical"


class ReviewState(str, Enum):
    AI_SUGGESTED = "ai_suggested"
    CONFIRMED = "confirmed"
    USER_MODIFIED = "user_modified"
    DISMISSED = "dismissed"


class AIExtractionRun(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    run_id: str
    matter_id: str
    business_id: str
    tool_slug: str
    document_ids: list[str] = Field(default_factory=list)
    idempotency_key: str
    token_budget: int
    actual_tokens: int | None = None
    cost_units: int | None = None
    status: Literal["pending", "completed", "partial", "failed", "superseded"]
    supersedes_run_id: str | None = None
    candidates_produced: int = 0
    candidates_accepted: int = 0
    candidates_dismissed: int = 0
    degradation_level: Literal["none", "partial", "full"] = "none"
    degraded_reason: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class LegalSourceCoverage(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    pages_analyzed: int = Field(default=0, ge=0)
    pages_total: int | None = Field(default=None, ge=0)
    pages_unreadable: list[int] = Field(default_factory=list)
    language_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    coverage_estimate: float | None = Field(default=None, ge=0.0, le=1.0)


READINESS_TIMELINE_HIGHLIGHT_LIMIT = 5
READINESS_HEARING_NOTE_LIMIT = 3
READINESS_VERIFIED_OBLIGATION_LIMIT = 15
READINESS_MISSING_INPUT_LIMIT = 10
READINESS_CHANGE_SIGNAL_LIMIT = 10
READINESS_LINKED_DOCUMENT_LIMIT = 50
READINESS_TIMELINE_TEXT_LIMIT = 300
READINESS_HEARING_NOTE_TEXT_LIMIT = 300
READINESS_OBLIGATION_TEXT_LIMIT = 120
READINESS_AI_SECTION_LIMIT = 3
READINESS_AI_SECTION_ITEM_LIMIT = 8
READINESS_AI_SECTION_TEXT_LIMIT = 1200
READINESS_AI_ITEM_TEXT_LIMIT = 300


def _truncate_text(value: Any, limit: int) -> Any:
    if isinstance(value, str) and len(value) > limit:
        return value[:limit].rstrip()
    return value


def _truncate_nested(value: Any, limit: int) -> Any:
    if isinstance(value, dict):
        return {key: _truncate_nested(item, limit) for key, item in value.items()}
    if isinstance(value, list):
        return [_truncate_nested(item, limit) for item in value]
    return _truncate_text(value, limit)


def _cap_dict_items(
    items: list[dict[str, Any]], *, max_items: int, text_limit: int
) -> list[dict[str, Any]]:
    return [
        _truncate_nested(dict(item), text_limit)
        for item in (items or [])[:max_items]
        if isinstance(item, dict)
    ]


class MatterReadinessContext(BaseModel):
    """Bounded matter memory Business Service is allowed to send to CE."""

    model_config = ConfigDict(str_strip_whitespace=True)

    matter: dict[str, Any] = Field(default_factory=dict)
    document_ids: list[str] = Field(
        default_factory=list, max_length=READINESS_LINKED_DOCUMENT_LIMIT
    )
    timeline_highlights: list[dict[str, Any]] = Field(
        default_factory=list, max_length=READINESS_TIMELINE_HIGHLIGHT_LIMIT
    )
    hearing_notes: list[dict[str, Any]] = Field(
        default_factory=list, max_length=READINESS_HEARING_NOTE_LIMIT
    )
    verified_obligations: list[dict[str, Any]] = Field(
        default_factory=list, max_length=READINESS_VERIFIED_OBLIGATION_LIMIT
    )
    missing_or_untrusted_inputs: list[dict[str, Any]] = Field(
        default_factory=list, max_length=READINESS_MISSING_INPUT_LIMIT
    )
    linked_documents: list[dict[str, Any]] = Field(
        default_factory=list, max_length=READINESS_LINKED_DOCUMENT_LIMIT
    )
    change_signals: list[dict[str, Any]] = Field(
        default_factory=list, max_length=READINESS_CHANGE_SIGNAL_LIMIT
    )
    source_coverage: dict[str, Any] = Field(default_factory=dict)
    staleness_warnings: list[str] = Field(
        default_factory=list, max_length=READINESS_MISSING_INPUT_LIMIT
    )

    @field_validator(
        "timeline_highlights",
        "hearing_notes",
        "verified_obligations",
        "missing_or_untrusted_inputs",
        "linked_documents",
        "change_signals",
        mode="before",
    )
    @classmethod
    def cap_context_list_lengths(cls, value: Any, info: Any) -> Any:
        limits = {
            "timeline_highlights": READINESS_TIMELINE_HIGHLIGHT_LIMIT,
            "hearing_notes": READINESS_HEARING_NOTE_LIMIT,
            "verified_obligations": READINESS_VERIFIED_OBLIGATION_LIMIT,
            "missing_or_untrusted_inputs": READINESS_MISSING_INPUT_LIMIT,
            "linked_documents": READINESS_LINKED_DOCUMENT_LIMIT,
            "change_signals": READINESS_CHANGE_SIGNAL_LIMIT,
        }
        limit = limits.get(info.field_name, READINESS_MISSING_INPUT_LIMIT)
        return list(value or [])[:limit]

    @field_validator("staleness_warnings", mode="before")
    @classmethod
    def cap_staleness_warnings(cls, value: Any) -> Any:
        return list(value or [])[:READINESS_MISSING_INPUT_LIMIT]

    @field_validator("document_ids", mode="before")
    @classmethod
    def cap_document_ids(cls, value: Any) -> Any:
        return list(value or [])[:READINESS_LINKED_DOCUMENT_LIMIT]

    @model_validator(mode="after")
    def enforce_context_caps(self) -> "MatterReadinessContext":
        self.timeline_highlights = _cap_dict_items(
            self.timeline_highlights,
            max_items=READINESS_TIMELINE_HIGHLIGHT_LIMIT,
            text_limit=READINESS_TIMELINE_TEXT_LIMIT,
        )
        self.hearing_notes = _cap_dict_items(
            self.hearing_notes,
            max_items=READINESS_HEARING_NOTE_LIMIT,
            text_limit=READINESS_HEARING_NOTE_TEXT_LIMIT,
        )
        self.verified_obligations = _cap_dict_items(
            self.verified_obligations,
            max_items=READINESS_VERIFIED_OBLIGATION_LIMIT,
            text_limit=READINESS_OBLIGATION_TEXT_LIMIT,
        )
        self.missing_or_untrusted_inputs = _cap_dict_items(
            self.missing_or_untrusted_inputs,
            max_items=READINESS_MISSING_INPUT_LIMIT,
            text_limit=READINESS_AI_ITEM_TEXT_LIMIT,
        )
        self.linked_documents = _cap_dict_items(
            self.linked_documents,
            max_items=READINESS_LINKED_DOCUMENT_LIMIT,
            text_limit=READINESS_AI_ITEM_TEXT_LIMIT,
        )
        self.change_signals = _cap_dict_items(
            self.change_signals,
            max_items=READINESS_CHANGE_SIGNAL_LIMIT,
            text_limit=READINESS_AI_ITEM_TEXT_LIMIT,
        )
        self.staleness_warnings = [
            str(item)[:READINESS_AI_ITEM_TEXT_LIMIT].rstrip()
            for item in self.staleness_warnings[:READINESS_MISSING_INPUT_LIMIT]
            if str(item or "").strip()
        ]
        return self


AIReadinessSectionKey = Literal[
    "last_order_summary",
    "next_hearing_preparation",
    "missing_untrusted_inputs",
]


class AIReadinessSectionCandidate(BaseModel):
    """One source-cited AI augmentation section proposed by CE/MCP."""

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    section_key: AIReadinessSectionKey
    title: str = Field(min_length=1, max_length=80)
    content: str = Field(min_length=1, max_length=READINESS_AI_SECTION_TEXT_LIMIT)
    items: list[dict[str, Any]] = Field(
        default_factory=list, max_length=READINESS_AI_SECTION_ITEM_LIMIT
    )
    source_document_ids: list[str] = Field(
        default_factory=list, max_length=READINESS_LINKED_DOCUMENT_LIMIT
    )
    source_refs: list[str] = Field(default_factory=list, max_length=30)
    trust_state: Literal["ai_extracted_needs_review", "cannot_determine"] = (
        "ai_extracted_needs_review"
    )
    confidence: Literal["high", "medium", "low", "cannot_determine"] = (
        "cannot_determine"
    )
    assumptions: list[str] = Field(
        default_factory=list, max_length=READINESS_MISSING_INPUT_LIMIT
    )
    cannot_determine: list[str] = Field(
        default_factory=list, max_length=READINESS_MISSING_INPUT_LIMIT
    )
    warnings: list[str] = Field(
        default_factory=list, max_length=READINESS_MISSING_INPUT_LIMIT
    )

    @model_validator(mode="after")
    def enforce_section_caps(self) -> "AIReadinessSectionCandidate":
        self.content = str(self.content)[:READINESS_AI_SECTION_TEXT_LIMIT].rstrip()
        self.items = _cap_dict_items(
            self.items,
            max_items=READINESS_AI_SECTION_ITEM_LIMIT,
            text_limit=READINESS_AI_ITEM_TEXT_LIMIT,
        )
        self.assumptions = [
            str(item)[:READINESS_AI_ITEM_TEXT_LIMIT].rstrip()
            for item in self.assumptions[:READINESS_MISSING_INPUT_LIMIT]
            if str(item or "").strip()
        ]
        self.cannot_determine = [
            str(item)[:READINESS_AI_ITEM_TEXT_LIMIT].rstrip()
            for item in self.cannot_determine[:READINESS_MISSING_INPUT_LIMIT]
            if str(item or "").strip()
        ]
        self.warnings = [
            str(item)[:READINESS_AI_ITEM_TEXT_LIMIT].rstrip()
            for item in self.warnings[:READINESS_MISSING_INPUT_LIMIT]
            if str(item or "").strip()
        ]
        return self


class AIReadinessAugmentationResult(BaseModel):
    """Structured CE/MCP result for Readiness Augmentation V1."""

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    status: Literal["completed", "partial", "failed"]
    degradation_level: Literal["none", "partial", "full"] = "none"
    degraded_reason: str | None = Field(default=None, max_length=300)
    degraded_sections: list[AIReadinessSectionKey] = Field(
        default_factory=list, max_length=READINESS_AI_SECTION_LIMIT
    )
    coverage_estimate: float | None = Field(default=None, ge=0.0, le=1.0)
    sections: list[AIReadinessSectionCandidate] = Field(
        default_factory=list, max_length=READINESS_AI_SECTION_LIMIT
    )
    token_usage: dict[str, Any] = Field(default_factory=dict)
    model_name: str | None = Field(default=None, max_length=120)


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


def _empty_string_to_none(value: Any) -> Any:
    if isinstance(value, str) and not value.strip():
        return None
    return value


def _normalize_document_ids(value: Any) -> Any:
    if value is None:
        return []
    return value


def _trim_unique_document_ids(value: list[str] | None) -> list[str]:
    seen: set[str] = set()
    document_ids: list[str] = []
    for raw_id in value or []:
        document_id = raw_id.strip() if isinstance(raw_id, str) else ""
        if document_id and document_id not in seen:
            seen.add(document_id)
            document_ids.append(document_id)
    return document_ids


def _normalize_document_links(value: Any) -> Any:
    if value is None:
        return []
    return value


def _trim_unique_document_links(
    value: list["LegalMatterDocumentLink"] | None,
) -> list["LegalMatterDocumentLink"]:
    seen: set[str] = set()
    links: list[LegalMatterDocumentLink] = []
    for link in value or []:
        document_id = link.document_id.strip()
        if document_id and document_id not in seen:
            seen.add(document_id)
            links.append(link)
    return links


def _normalize_tags(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, str):
        return [tag.strip() for tag in value.split(",")]
    return value


def _trim_unique_tags(value: list[str] | None) -> list[str]:
    seen: set[str] = set()
    tags: list[str] = []
    for raw_tag in value or []:
        tag = raw_tag.strip() if isinstance(raw_tag, str) else ""
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            tags.append(tag)
    return tags


def _normalize_string_list(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return value


def _trim_unique_string_list(value: list[str] | None) -> list[str]:
    seen: set[str] = set()
    items: list[str] = []
    for raw_item in value or []:
        item = raw_item.strip() if isinstance(raw_item, str) else ""
        if item and item.lower() not in seen:
            seen.add(item.lower())
            items.append(item)
    return items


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
    court_stage: str | None = Field(default=None, max_length=180)
    current_purpose: str | None = Field(default=None, max_length=180)

    client_name: str = Field(min_length=1, max_length=200)
    client_role: ClientRole = ClientRole.petitioner
    opponent_name: str | None = Field(default=None, max_length=200)
    petitioners: list[str] = Field(default_factory=list, max_length=24)
    respondents: list[str] = Field(default_factory=list, max_length=24)
    advocates: list[str] = Field(default_factory=list, max_length=50)
    respondent_advocates: list[str] = Field(default_factory=list, max_length=50)
    acts_sections: list[str] = Field(default_factory=list, max_length=50)

    next_date: date | None = None
    limitation_date: date | None = None
    filing_date: date | None = None
    registration_date: date | None = None
    decision_date: date | None = None
    first_hearing_date: date | None = None
    last_hearing_date: date | None = None
    last_business_text: str | None = Field(default=None, max_length=2000)
    provider_data_modified_at: datetime | None = None

    linked_project_id: str | None = Field(default=None, max_length=120)
    linked_document_ids: list[str] = Field(default_factory=list, max_length=100)

    practice_area: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=4000)
    tags: list[str] = Field(default_factory=list, max_length=24)
    case_duration_days: int | None = Field(default=None, ge=0)
    hearing_count: int | None = Field(default=None, ge=0)
    order_count: int | None = Field(default=None, ge=0)
    district: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=80)
    judges: list[str] = Field(default_factory=list, max_length=24)

    _empty_string_to_none = field_validator(
        "case_type",
        "case_type_full",
        "case_number",
        "filing_number",
        "registration_number",
        "court_stage",
        "current_purpose",
        "opponent_name",
        "linked_project_id",
        "practice_area",
        "notes",
        "last_business_text",
        "district",
        "state",
        mode="before",
    )(_empty_string_to_none)
    _normalize_cnr_number = field_validator("cnr_number", mode="before")(
        normalize_cnr_number
    )
    _normalize_document_ids = field_validator("linked_document_ids", mode="before")(
        _normalize_document_ids
    )
    _trim_unique_document_ids = field_validator("linked_document_ids")(
        _trim_unique_document_ids
    )
    _normalize_petitioners = field_validator("petitioners", mode="before")(
        _normalize_string_list
    )
    _trim_unique_petitioners = field_validator("petitioners")(_trim_unique_string_list)
    _normalize_respondents = field_validator("respondents", mode="before")(
        _normalize_string_list
    )
    _trim_unique_respondents = field_validator("respondents")(_trim_unique_string_list)
    _normalize_advocates = field_validator("advocates", mode="before")(
        _normalize_string_list
    )
    _trim_unique_advocates = field_validator("advocates")(_trim_unique_string_list)
    _normalize_respondent_advocates = field_validator(
        "respondent_advocates", mode="before"
    )(_normalize_string_list)
    _trim_unique_respondent_advocates = field_validator("respondent_advocates")(
        _trim_unique_string_list
    )
    _normalize_acts_sections = field_validator("acts_sections", mode="before")(
        _normalize_string_list
    )
    _trim_unique_acts_sections = field_validator("acts_sections")(
        _trim_unique_string_list
    )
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
    petitioners: list[str] | None = Field(default=None, max_length=24)
    respondents: list[str] | None = Field(default=None, max_length=24)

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
    _normalize_cnr_number = field_validator("cnr_number", mode="before")(
        normalize_cnr_number
    )
    _normalize_document_ids = field_validator("linked_document_ids", mode="before")(
        _normalize_document_ids
    )
    _trim_unique_document_ids = field_validator("linked_document_ids")(
        _trim_unique_document_ids
    )
    _normalize_petitioners = field_validator("petitioners", mode="before")(
        _normalize_string_list
    )
    _trim_unique_petitioners = field_validator("petitioners")(_trim_unique_string_list)
    _normalize_respondents = field_validator("respondents", mode="before")(
        _normalize_string_list
    )
    _trim_unique_respondents = field_validator("respondents")(_trim_unique_string_list)
    _normalize_tags = field_validator("tags", mode="before")(_normalize_tags)
    _trim_unique_tags = field_validator("tags")(_trim_unique_tags)


class LegalMatterDocumentLink(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    document_id: str = Field(min_length=1, max_length=120)
    role: LegalMatterDocumentRole = LegalMatterDocumentRole.other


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
    court_stage: str | None = None
    current_purpose: str | None = None

    client_name: str
    client_role: str
    opponent_name: str | None = None
    petitioners: list[str] = Field(default_factory=list)
    respondents: list[str] = Field(default_factory=list)
    advocates: list[str] = Field(default_factory=list)
    respondent_advocates: list[str] = Field(default_factory=list)
    acts_sections: list[str] = Field(default_factory=list)

    next_date: str | None = None
    limitation_date: str | None = None
    filing_date: str | None = None
    registration_date: str | None = None
    decision_date: str | None = None
    first_hearing_date: str | None = None
    last_hearing_date: str | None = None
    last_business_text: str | None = None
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
    sync_status: str | None = None
    last_refresh_snapshot_id: str | None = None
    trust_state: str | None = None
    unreviewed_change_signal_count: int = 0
    latest_change_signal_at: datetime | None = None
    case_lifecycle: LegalCaseLifecycleSignal | None = None
    case_duration_days: int | None = None
    hearing_count: int | None = None
    order_count: int | None = None
    district: str | None = None
    state: str | None = None
    judges: list[str] = Field(default_factory=list)

    is_active: bool
    created_at: datetime
    updated_at: datetime


class LegalDashboardMatterSummary(BaseModel):
    """Matter row for the legal morning dashboard."""

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    matter_id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=240)
    court_name: str | None = Field(default=None, max_length=240)
    cnr_number: str | None = Field(default=None, max_length=80)
    next_date: str | None = Field(default=None, max_length=40)
    hearing_purpose: str | None = Field(default=None, max_length=120)
    status: str | None = Field(default=None, max_length=80)
    lifecycle_state: LegalCaseLifecycleState | None = None
    action_label: str = Field(default="Open matter", max_length=80)
    last_synced_at: datetime | None = None


class LegalDashboardObligationSummary(BaseModel):
    """Obligation row for dashboard-level attention queues."""

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    action_id: str | None = Field(default=None, max_length=120)
    matter_id: str = Field(min_length=1, max_length=120)
    matter_title: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1, max_length=1000)
    lawyer_action: str | None = Field(default=None, max_length=160)
    due_date: str | None = Field(default=None, max_length=40)
    days_overdue: int | None = None
    priority: str | None = Field(default=None, max_length=40)
    relevance: LegalObligationRelevance = LegalObligationRelevance.unknown


class LegalDashboardCoverageGaps(BaseModel):
    """Document and proof coverage numbers shown on the legal dashboard."""

    matters_without_order_pdf: int = Field(default=0, ge=0)
    linked_order_pdfs: int = Field(default=0, ge=0)
    processed_order_pdfs: int = Field(default=0, ge=0)
    unprocessed_order_pdfs: int = Field(default=0, ge=0)
    obligations_without_proof: int = Field(default=0, ge=0)


class LegalDashboardSummaryResponse(BaseModel):
    """Server-owned summary contract for the Legal command center."""

    model_config = ConfigDict(use_enum_values=True)

    as_of: datetime
    matter_count: int = Field(default=0, ge=0)
    summarized_matter_count: int = Field(default=0, ge=0)
    active_matter_count: int = Field(default=0, ge=0)
    disposed_needing_action_count: int = Field(default=0, ge=0)
    today: list[LegalDashboardMatterSummary] = Field(
        default_factory=list, max_length=10
    )
    this_week: list[LegalDashboardMatterSummary] = Field(
        default_factory=list, max_length=10
    )
    overdue_obligations: list[LegalDashboardObligationSummary] = Field(
        default_factory=list, max_length=10
    )
    unreviewed_obligations: list[LegalDashboardObligationSummary] = Field(
        default_factory=list, max_length=10
    )
    court_updates: list[LegalDashboardMatterSummary] = Field(
        default_factory=list, max_length=10
    )
    overdue_obligation_count: int = Field(default=0, ge=0)
    unreviewed_count: int = Field(default=0, ge=0)
    court_updates_count: int = Field(default=0, ge=0)
    coverage_gaps: LegalDashboardCoverageGaps = Field(
        default_factory=LegalDashboardCoverageGaps
    )
    last_activity_at: datetime | None = None


class LegalProviderWarning(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    code: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=500)
    field: str | None = Field(default=None, max_length=160)
    trust_state: LegalProviderTrustState = LegalProviderTrustState.cannot_determine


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
    respondent_advocates: list[str] = Field(
        default_factory=list, description="Opponent's counsel names"
    )
    acts_sections: list[str] = Field(default_factory=list)
    next_date: str | None = Field(default=None, max_length=40)
    filing_date: str | None = Field(default=None, max_length=40)
    registration_date: str | None = Field(default=None, max_length=40)
    decision_date: str | None = Field(
        default=None, max_length=40, description="Date of final decision/disposal"
    )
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
    contested_status: str | None = Field(
        default=None, max_length=80, description="CONTESTED or UNCONTESTED"
    )
    case_duration_days: int | None = Field(
        default=None, ge=0, description="Total days from filing to disposal"
    )
    hearing_count: int | None = Field(
        default=None, ge=0, description="Total number of hearings"
    )
    order_count: int | None = Field(default=None, ge=0)
    district: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=80)
    judges: list[str] = Field(
        default_factory=list, description="Current/last presiding judge(s)"
    )
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)
    raw_snapshot_id: str | None = Field(default=None, max_length=120)
    trust_state: LegalProviderTrustState = (
        LegalProviderTrustState.ai_extracted_needs_review
    )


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
    next_hearing_date: str | None = Field(
        default=None, max_length=40, description="Next date given at this hearing"
    )
    source_type: str = Field(default="court_data", max_length=80)
    source_ref: str | None = Field(default=None, max_length=240)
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
    trust_state: LegalProviderTrustState = (
        LegalProviderTrustState.ai_extracted_needs_review
    )
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)

    _normalize_source_order_ids = field_validator("source_order_ids", mode="before")(
        _normalize_string_list
    )
    _trim_unique_source_order_ids = field_validator("source_order_ids")(
        _trim_unique_string_list
    )
    _normalize_linked_document_ids = field_validator(
        "linked_document_ids", mode="before"
    )(_normalize_document_ids)
    _trim_unique_linked_document_ids = field_validator("linked_document_ids")(
        _trim_unique_document_ids
    )
    _normalize_context_reasons = field_validator("context_reasons", mode="before")(
        _normalize_string_list
    )
    _trim_unique_context_reasons = field_validator("context_reasons")(
        _trim_unique_string_list
    )
    _normalize_note_document_ids = field_validator("note_document_ids", mode="before")(
        _normalize_document_ids
    )
    _trim_unique_note_document_ids = field_validator("note_document_ids")(
        _trim_unique_document_ids
    )
    _normalize_note_directions = field_validator("note_directions", mode="before")(
        _normalize_string_list
    )
    _trim_unique_note_directions = field_validator("note_directions")(
        _trim_unique_string_list
    )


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
    trust_state: LegalProviderTrustState = (
        LegalProviderTrustState.ai_extracted_needs_review
    )
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)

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
    trust_state: LegalProviderTrustState = (
        LegalProviderTrustState.ai_extracted_needs_review
    )
    is_new_since_last_review: bool = True


class LegalCourtImportSnapshot(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource
    provider_request_id: str | None = Field(default=None, max_length=160)
    request_kind: str = Field(min_length=1, max_length=120)
    request_hash: str | None = Field(default=None, max_length=160)
    normalized_payload: dict[str, Any] = Field(default_factory=dict)
    raw_payload: dict[str, Any] | list[Any] | None = None
    warnings: list[LegalProviderWarning] = Field(default_factory=list)
    created_at: datetime
    redacted: bool = True
    stored: bool = False


class LegalAuthoritySearchResult(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource = LegalProviderSource.indian_kanoon
    document_id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=500)
    headline: str | None = Field(default=None, max_length=2000)
    docsource: str | None = Field(default=None, max_length=240)
    court: str | None = Field(default=None, max_length=240)
    date: str | None = Field(default=None, max_length=40)
    citations: list[str] = Field(default_factory=list)
    url: str | None = Field(default=None, max_length=2000)
    trust_state: LegalProviderTrustState = (
        LegalProviderTrustState.ai_extracted_needs_review
    )
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)


class LegalAuthorityFragment(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource = LegalProviderSource.indian_kanoon
    document_id: str = Field(min_length=1, max_length=120)
    title: str | None = Field(default=None, max_length=500)
    query: str | None = Field(default=None, max_length=500)
    headline: str | None = Field(default=None, max_length=4000)
    fragment_html: str | None = Field(default=None, max_length=20000)
    trust_state: LegalProviderTrustState = (
        LegalProviderTrustState.ai_extracted_needs_review
    )
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)


class LegalCitationCandidate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource = LegalProviderSource.indian_kanoon
    citation: str | None = Field(default=None, max_length=240)
    title: str | None = Field(default=None, max_length=500)
    document_id: str | None = Field(default=None, max_length=120)
    court: str | None = Field(default=None, max_length=240)
    date: str | None = Field(default=None, max_length=40)
    source_ref: str | None = Field(default=None, max_length=240)
    trust_state: LegalProviderTrustState = LegalProviderTrustState.cannot_determine
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)


class LegalAuthorityDocument(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    provider: LegalProviderSource = LegalProviderSource.indian_kanoon
    document_id: str = Field(min_length=1, max_length=120)
    title: str | None = Field(default=None, max_length=500)
    docsource: str | None = Field(default=None, max_length=240)
    court: str | None = Field(default=None, max_length=240)
    date: str | None = Field(default=None, max_length=40)
    body_html: str | None = None
    body_text: str | None = None
    citations: list[LegalCitationCandidate] = Field(default_factory=list)
    cited_by: list[LegalCitationCandidate] = Field(default_factory=list)
    trust_state: LegalProviderTrustState = (
        LegalProviderTrustState.ai_extracted_needs_review
    )
    source_warnings: list[LegalProviderWarning] = Field(default_factory=list)


class ImportLegalMatterPreviewRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    cnr_number: str = Field(min_length=8, max_length=32)
    refresh_if_missing: bool = True

    _normalize_cnr_number = field_validator("cnr_number", mode="before")(
        normalize_cnr_number
    )


class ConfirmLegalMatterImportRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    snapshot_id: str = Field(min_length=1, max_length=120)
    matter: CreateLegalMatterRequest | None = None
    client_role: ClientRole | None = None

    @model_validator(mode="after")
    def _require_client_role_for_auto_confirm(self):
        if self.matter is None and self.client_role is None:
            raise ValueError(
                "client_role is required when confirming an imported matter"
            )
        return self


class ReviewLegalObligationRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    decision: LegalObligationReviewDecision | None = None
    review_status: (
        LegalObligationReviewStatus | LegalObligationReviewDecision | None
    ) = None
    lifecycle_status: LegalObligationLifecycleStatus | None = None
    description: str | None = Field(default=None, max_length=1000)
    review_note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _validate_review_payload(self):
        status_value = self.review_status or self.decision
        if (
            status_value is None
            and self.lifecycle_status is None
            and not (self.description or "").strip()
        ):
            raise ValueError(
                "decision, review_status, lifecycle_status, or description is required"
            )
        if (
            self._review_value(status_value)
            == LegalObligationReviewDecision.edited.value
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
            if isinstance(
                value, (LegalObligationReviewDecision, LegalObligationReviewStatus)
            )
            else str(value or "")
        )


class ExtractLegalObligationsRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    document_ids: list[str] = Field(default_factory=list, max_length=20)
    idempotency_key: str | None = Field(default=None, max_length=200)
    force_rerun: bool = Field(
        default=False,
        description="Force a new extraction run even if a prior run exists for the same documents.",
    )

    _normalize_document_ids = field_validator("document_ids", mode="before")(
        _normalize_document_ids
    )
    _trim_unique_document_ids = field_validator("document_ids")(
        _trim_unique_document_ids
    )


class LegalObligationExtractionRunResponse(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    run_id: str
    status: Literal[
        "pending", "completed", "partial", "failed", "superseded", "skipped"
    ]
    message: str | None = None
    document_ids: list[str] = Field(default_factory=list)
    candidates_produced: int = 0
    candidates_accepted: int = 0
    candidates_dismissed: int = 0
    candidates_downgraded: int = 0
    candidates_rejected: int = 0
    degradation_level: Literal["none", "partial", "full"] = "none"
    degraded_reason: str | None = None
    skipped_document_ids: list[str] = Field(default_factory=list)
    source_coverage: LegalSourceCoverage | None = None


class ReviewLegalChangeSignalRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    reviewed: bool = True
    review_note: str | None = Field(default=None, max_length=1000)


class LinkLegalMatterDocumentsRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    linked_document_ids: list[str] = Field(default_factory=list, max_length=100)
    linked_documents: list[LegalMatterDocumentLink] = Field(
        default_factory=list, max_length=100
    )

    _normalize_document_ids = field_validator("linked_document_ids", mode="before")(
        _normalize_document_ids
    )
    _trim_unique_document_ids = field_validator("linked_document_ids")(
        _trim_unique_document_ids
    )
    _normalize_document_links = field_validator("linked_documents", mode="before")(
        _normalize_document_links
    )
    _trim_unique_document_links = field_validator("linked_documents")(
        _trim_unique_document_links
    )

    def normalized_links(self) -> list[LegalMatterDocumentLink]:
        if self.linked_documents:
            return self.linked_documents
        return [
            LegalMatterDocumentLink(
                document_id=document_id, role=LegalMatterDocumentRole.other
            )
            for document_id in self.linked_document_ids
        ]


class LinkLegalObligationProofDocumentsRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    proof_document_ids: list[str] = Field(default_factory=list, max_length=100)

    _normalize_document_ids = field_validator("proof_document_ids", mode="before")(
        _normalize_document_ids
    )
    _trim_unique_document_ids = field_validator("proof_document_ids")(
        _trim_unique_document_ids
    )


class LinkLegalTimelineDocumentRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    document_id: str = Field(min_length=1, max_length=120)
    role: LegalMatterDocumentRole = LegalMatterDocumentRole.order


class LogLegalHearingOutcomeRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str | None = Field(default=None, max_length=120)
    hearing_date: date
    outcome: str = Field(min_length=1, max_length=500)
    next_date: date | None = None
    directions: list[str] = Field(default_factory=list, max_length=10)
    document_ids: list[str] = Field(default_factory=list, max_length=20)

    _normalize_directions = field_validator("directions", mode="before")(
        _normalize_string_list
    )
    _trim_unique_directions = field_validator("directions")(_trim_unique_string_list)
    _normalize_document_ids = field_validator("document_ids", mode="before")(
        _normalize_document_ids
    )
    _trim_unique_document_ids = field_validator("document_ids")(
        _trim_unique_document_ids
    )


class LegalReadinessPacketFeedbackRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    missed_important: bool = False
    feedback_text: str | None = Field(default=None, max_length=1000)


class AugmentLegalReadinessRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    base_packet_id: str | None = Field(default=None, max_length=120)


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
    warnings: list[LegalProviderWarning] = Field(default_factory=list)


class LegalHearingOutcomeResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    matter: LegalMatterResponse
    timeline_event: "LegalTimelineEventResponse"
    obligation_candidates: list["LegalActionLedgerItemResponse"] = Field(
        default_factory=list
    )


class LegalMatterImportPreviewResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    status: Literal["ready"] = "ready"
    snapshot_id: str
    snapshot_expires_at: datetime
    provider: LegalProviderSource
    matter: LegalMatterImportDraft
    timeline_events: list[LegalTimelineEventDraft] = Field(default_factory=list)
    orders: list[LegalCourtOrderDraft] = Field(default_factory=list)
    obligation_candidates: list[LegalObligationCandidateDraft] = Field(
        default_factory=list
    )
    change_signals: list[LegalChangeSignalDraft] = Field(default_factory=list)
    warnings: list[LegalProviderWarning] = Field(default_factory=list)


class LegalMatterImportRefreshResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    status: Literal["refresh_requested", "refresh_pending", "not_found_after_refresh"]
    cnr_number: str
    provider: LegalProviderSource
    message: str = Field(min_length=1, max_length=300)
    checked_at: datetime
    retry_after_seconds: int = Field(default=10, ge=1, le=60)
    max_wait_seconds: int = Field(default=30, ge=10, le=120)
    snapshot_id: str | None = None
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
    normalized_payload: dict[str, Any] = Field(default_factory=dict)
    raw_payload: dict[str, Any] | list[Any] | None = None


class LegalTimelineEventResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    event_id: str
    matter_id: str
    business_id: str
    event_type: str
    event_date: str | None = None
    title: str
    description: str | None = None
    business_text: str | None = None
    court_officer: str | None = None
    next_purpose: str | None = None
    next_hearing_date: str | None = None
    source_type: str
    source_ref: str | None = None
    source_order_id: str | None = None
    source_order_ids: list[str] = Field(default_factory=list)
    linked_document_id: str | None = None
    linked_document_ids: list[str] = Field(default_factory=list)
    importance: LegalTimelineImportance = LegalTimelineImportance.normal
    context_reasons: list[str] = Field(default_factory=list)
    hearing_note: str | None = None
    note_document_ids: list[str] = Field(default_factory=list)
    note_directions: list[str] = Field(default_factory=list)
    note_updated_at: datetime | None = None
    note_updated_by: str | None = None
    source_snapshot_id: str | None = None
    confidence: float | None = None
    review_status: str
    review_state: ReviewState = ReviewState.CONFIRMED
    trust_state: str
    provenance: ContentProvenance | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime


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
    proof_required: str | None = None
    proof_document_ids: list[str] = Field(default_factory=list)
    confidence: float | None = None
    review_status: LegalObligationReviewStatus = LegalObligationReviewStatus.unreviewed
    lifecycle_status: LegalObligationLifecycleStatus = (
        LegalObligationLifecycleStatus.open
    )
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


class LegalChangeSignalResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    change_id: str
    matter_id: str
    business_id: str
    change_kind: str
    title: str
    description: str | None = None
    detected_at: datetime
    source_type: str
    source_ref: str | None = None
    source_snapshot_id: str | None = None
    previous_value: Any | None = None
    new_value: Any | None = None
    trust_state: str
    is_new_since_last_review: bool
    reviewed_at: datetime | None = None
    reviewed_by: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class LegalReadinessSection(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    section_key: str
    title: str
    content: str
    items: list[dict[str, Any]] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)
    trust_state: str = "unreviewed"
    review_state: ReviewState = ReviewState.CONFIRMED
    provenance: ContentProvenance | None = None
    warnings: list[str] = Field(default_factory=list)


class LegalReadinessPacketResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    packet_id: str
    business_id: str
    matter_id: str
    generated_at: datetime
    generated_by: str
    status: LegalReadinessStatus = LegalReadinessStatus.completed
    sections: list[LegalReadinessSection] = Field(default_factory=list)
    source_list: list[dict[str, Any]] = Field(default_factory=list)
    source_map: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    staleness_warnings: list[str] = Field(default_factory=list)
    linked_document_ids: list[str] = Field(default_factory=list)
    timeline_event_ids: list[str] = Field(default_factory=list)
    obligation_ids: list[str] = Field(default_factory=list)
    change_signal_ids: list[str] = Field(default_factory=list)
    ai_sections: str = "pending_phase_3"
    step_trace: list[dict[str, Any]] = Field(default_factory=list)
    degradation_level: Literal["none", "partial", "full"] = "none"
    degraded_sections: list[str] = Field(default_factory=list)
    degraded_reason: str | None = None
    ai_sections_included: bool = False
    model_metadata: dict[str, Any] = Field(default_factory=dict)
    coverage_summary: str | None = None
    source_coverage: dict[str, Any] = Field(default_factory=dict)
    missed_important_feedback: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int
    created_at: datetime
