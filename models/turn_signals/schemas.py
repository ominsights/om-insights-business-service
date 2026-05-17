"""
Turn signal ingestion models.

These models capture append-only post-query analytics emitted by the
Context Engine after a response is returned to the user.
"""

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class TokenUsageSnapshot(BaseModel):
    """Token usage for one model pass."""

    input: int = Field(default=0, ge=0)
    output: int = Field(default=0, ge=0)
    total: int = Field(default=0, ge=0)


class TurnTokenUsage(BaseModel):
    """Combined token usage across Pass 1 and optional Pass 2."""

    pass1: TokenUsageSnapshot = Field(default_factory=TokenUsageSnapshot)
    pass2: TokenUsageSnapshot = Field(default_factory=TokenUsageSnapshot)
    combined: TokenUsageSnapshot = Field(default_factory=TokenUsageSnapshot)


class TurnSignalRequest(BaseModel):
    """Internal CE -> Business Service turn signal event."""

    signal_version: str = Field(default="turn_signal.v1", max_length=50)
    request_id: str = Field(..., min_length=3, max_length=100)
    trace_id: Optional[str] = Field(default=None, max_length=100)
    business_id: Optional[str] = Field(default=None, max_length=100)
    session_id: Optional[str] = Field(default=None, max_length=100)
    user_id: Optional[str] = Field(default=None, max_length=100)
    turn_number: Optional[int] = Field(default=None, ge=0)

    query_type: Optional[str] = Field(default="unknown", max_length=50)
    response_mode: Optional[str] = Field(default="auto", max_length=50)
    document_scoped: bool = False

    tool_selection_source: Literal["user", "llm", "none"] = "none"
    tools_selected: List[str] = Field(default_factory=list)
    tools_auto_inserted: List[str] = Field(default_factory=list)
    tools_empty_result: List[str] = Field(default_factory=list)
    retrieval_recovery_used: bool = False

    cache_tier_hit: Optional[str] = Field(default=None, max_length=50)
    token_usage: TurnTokenUsage = Field(default_factory=TurnTokenUsage)

    document_ids: List[str] = Field(default_factory=list)
    document_filenames: List[str] = Field(default_factory=list)

    kb_entry_ids: List[str] = Field(default_factory=list)
    kb_refinement_triggered: bool = False
    kb_refinement_accepted: bool = False

    persistence_status: Literal["success", "partial", "failed"] = "success"
    persistence_mode: Literal["full", "essential"] = "full"

    @field_validator(
        "tools_selected",
        "tools_auto_inserted",
        "tools_empty_result",
        "document_ids",
        "document_filenames",
        "kb_entry_ids",
        mode="before",
    )
    @classmethod
    def _dedupe_string_lists(cls, value):
        if value is None:
            return []
        items = value if isinstance(value, list) else [value]
        seen = set()
        clean = []
        for item in items:
            text = str(item).strip()
            if text and text not in seen:
                seen.add(text)
                clean.append(text)
        return clean[:50]
