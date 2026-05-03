"""Pydantic models for the Legal vertical matter registry."""

from datetime import date, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MatterType(str, Enum):
    litigation = "litigation"
    advisory = "advisory"
    transactional = "transactional"
    arbitration = "arbitration"


class MatterStatus(str, Enum):
    active = "active"
    disposed = "disposed"
    archived = "archived"
    stayed = "stayed"


class CourtType(str, Enum):
    supreme_court = "supreme_court"
    high_court = "high_court"
    district_court = "district_court"
    tribunal = "tribunal"
    consumer_forum = "consumer_forum"
    nclt = "nclt"
    arbitration = "arbitration"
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


class LegalMatterBase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    title: str = Field(min_length=1, max_length=240)
    matter_type: MatterType = MatterType.litigation
    status: MatterStatus = MatterStatus.active

    court_type: CourtType = CourtType.district_court
    court_name: str = Field(min_length=1, max_length=240)
    case_type: str | None = Field(default=None, max_length=160)
    case_number: str | None = Field(default=None, max_length=120)
    cnr_number: str | None = Field(default=None, max_length=80)
    filing_number: str | None = Field(default=None, max_length=120)

    client_name: str = Field(min_length=1, max_length=200)
    client_role: ClientRole = ClientRole.petitioner
    opponent_name: str | None = Field(default=None, max_length=200)

    next_date: date | None = None
    limitation_date: date | None = None
    filing_date: date | None = None

    linked_project_id: str | None = Field(default=None, max_length=120)
    linked_document_ids: list[str] = Field(default_factory=list, max_length=100)

    practice_area: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=4000)
    tags: list[str] = Field(default_factory=list, max_length=24)

    _empty_string_to_none = field_validator(
        "case_type",
        "case_number",
        "cnr_number",
        "filing_number",
        "opponent_name",
        "linked_project_id",
        "practice_area",
        "notes",
        mode="before",
    )(_empty_string_to_none)
    _normalize_document_ids = field_validator("linked_document_ids", mode="before")(
        _normalize_document_ids
    )
    _trim_unique_document_ids = field_validator("linked_document_ids")(_trim_unique_document_ids)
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
        "cnr_number",
        "filing_number",
        "opponent_name",
        "linked_project_id",
        "practice_area",
        "notes",
        mode="before",
    )(_empty_string_to_none)
    _normalize_document_ids = field_validator("linked_document_ids", mode="before")(
        _normalize_document_ids
    )
    _trim_unique_document_ids = field_validator("linked_document_ids")(_trim_unique_document_ids)
    _normalize_tags = field_validator("tags", mode="before")(_normalize_tags)
    _trim_unique_tags = field_validator("tags")(_trim_unique_tags)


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
    case_number: str | None = None
    cnr_number: str | None = None
    filing_number: str | None = None

    client_name: str
    client_role: str
    opponent_name: str | None = None

    next_date: str | None = None
    limitation_date: str | None = None
    filing_date: str | None = None

    linked_project_id: str | None = None
    linked_document_ids: list[str] = Field(default_factory=list)

    practice_area: str | None = None
    notes: str | None = None
    tags: list[str] = Field(default_factory=list)

    next_date_source: str | None = None
    last_verified_at: datetime | None = None

    is_active: bool
    created_at: datetime
    updated_at: datetime
