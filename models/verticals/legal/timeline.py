"""Legal timeline and hearing-note models.

Timeline DTOs cover court events, document links to events, and hearing outcome
logging. Action-ledger summaries are imported only for hearing outcome responses.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from models.core.provenance import ContentProvenance
from models.verticals.legal.enums import LegalTimelineImportance, ReviewState
from models.verticals.legal.matter import LegalMatterDocumentRole, LegalMatterResponse
from models.verticals.legal.obligations import LegalActionLedgerItemResponse
from models.verticals.legal.validators import (
    _normalize_document_ids,
    _normalize_string_list,
    _trim_unique_document_ids,
    _trim_unique_string_list,
)


class LinkLegalTimelineDocumentRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    document_id: str = Field(min_length=1, max_length=120)
    role: LegalMatterDocumentRole = LegalMatterDocumentRole.order


class LogLegalHearingOutcomeRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str | None = Field(default=None, max_length=120)
    client_request_id: str | None = Field(default=None, max_length=120)
    hearing_date: date
    outcome: str = Field(min_length=1, max_length=500)
    next_date: date | None = None
    directions: list[str] = Field(default_factory=list, max_length=10)
    document_ids: list[str] = Field(default_factory=list, max_length=20)

    _normalize_directions = field_validator("directions", mode="before")(_normalize_string_list)
    _trim_unique_directions = field_validator("directions")(_trim_unique_string_list)
    _normalize_document_ids = field_validator("document_ids", mode="before")(_normalize_document_ids)
    _trim_unique_document_ids = field_validator("document_ids")(_trim_unique_document_ids)


class LegalHearingOutcomeResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    matter: LegalMatterResponse
    timeline_event: "LegalTimelineEventResponse"
    obligation_candidates: list["LegalActionLedgerItemResponse"] = Field(default_factory=list)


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


# This response references `LegalTimelineEventResponse` before the class body
# appears in this file. Rebuild once at import time so Pydantic resolves the
# forward reference without every caller needing to know about the split.
LegalHearingOutcomeResponse.model_rebuild()
