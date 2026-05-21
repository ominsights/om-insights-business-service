"""Schemas for observe-only post-turn learning observations."""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

LearningObservationScope = Literal["session", "user", "business_candidate"]
LearningObservationType = Literal[
    "preference",
    "work_style",
    "durable_fact",
    "recurring_instruction",
    "decision",
    "open_task",
]
LearningObservationSourceType = Literal[
    "user_explicit",
    "repeated_behavior",
    "tool_evidence",
    "assistant_claim",
]


class LearningObservationCandidate(BaseModel):
    """One candidate observed from a completed CE turn."""

    model_config = ConfigDict(extra="ignore")

    scope: LearningObservationScope
    type: LearningObservationType
    text: str = Field(..., min_length=3, max_length=1000)
    confidence: float = Field(..., ge=0.0, le=1.0)
    source_type: LearningObservationSourceType
    evidence: Dict[str, Any] = Field(default_factory=dict)
    status: Literal["observed"] = "observed"

    @field_validator("text")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        return " ".join(str(value or "").strip().split())

    @field_validator("evidence")
    @classmethod
    def _cap_evidence(cls, value: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(value, dict):
            return {}
        allowed = {
            "request_id",
            "trace_id",
            "session_id",
            "conversation_id",
            "user_id",
            "document_ids",
            "document_filenames",
            "source_refs",
            "turn_id",
        }
        capped: Dict[str, Any] = {}
        for key in allowed:
            item = value.get(key)
            if item in (None, "", []):
                continue
            if key in {"document_ids", "document_filenames", "source_refs"}:
                capped[key] = cls._bounded_string_list(item)
            else:
                capped[key] = str(item)[:240]
        return capped

    @staticmethod
    def _bounded_string_list(value: Any) -> List[str]:
        values = value if isinstance(value, list) else [value]
        clean: list[str] = []
        seen: set[str] = set()
        for item in values:
            text = str(item or "").strip()[:240]
            if text and text not in seen:
                seen.add(text)
                clean.append(text)
            if len(clean) >= 20:
                break
        return clean


class LearningObservationIngestRequest(BaseModel):
    """Internal CE -> BS request to store observed learning candidates."""

    model_config = ConfigDict(extra="ignore")

    request_id: Optional[str] = Field(default=None, max_length=120)
    trace_id: Optional[str] = Field(default=None, max_length=120)
    session_id: Optional[str] = Field(default=None, max_length=120)
    conversation_id: Optional[str] = Field(default=None, max_length=120)
    user_id: Optional[str] = Field(default=None, max_length=120)
    source: Literal["context_engine.post_turn_learning"] = "context_engine.post_turn_learning"
    mode: Literal["observe"] = "observe"
    candidates: List[LearningObservationCandidate] = Field(default_factory=list, max_length=20)

    @field_validator("candidates")
    @classmethod
    def _dedupe_candidates(
        cls, value: List[LearningObservationCandidate]
    ) -> List[LearningObservationCandidate]:
        seen: set[tuple[str, str, str, str]] = set()
        clean: list[LearningObservationCandidate] = []
        for candidate in value or []:
            key = (
                candidate.scope,
                candidate.type,
                candidate.source_type,
                candidate.text.casefold(),
            )
            if key in seen:
                continue
            seen.add(key)
            clean.append(candidate)
        return clean[:20]
