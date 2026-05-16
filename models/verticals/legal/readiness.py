"""Legal matter readiness models.

Readiness models describe the source-backed packet shown to lawyers before a
hearing. AI augmentation is optional and explicitly marked in the response.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from models.core.provenance import ContentProvenance
from models.verticals.legal.enums import LegalReadinessStatus, ReviewState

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

class LegalReadinessPacketFeedbackRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    missed_important: bool = False
    feedback_text: str | None = Field(default=None, max_length=1000)

class AugmentLegalReadinessRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    base_packet_id: str | None = Field(default=None, max_length=120)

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
    ai_sections: str = "not_included"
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
