"""Reusable content provenance contracts for generated or imported content."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


ContentSourceType = Literal[
    "provider_import",
    "user_manual",
    "ai_extracted",
    "ai_enhanced",
]
ContentConfidence = Literal["high", "medium", "low", "cannot_determine"]


class ContentProvenance(BaseModel):
    """Who or what created content, plus enough trace data to audit it."""

    model_config = ConfigDict(str_strip_whitespace=True)

    source_type: ContentSourceType
    confidence: ContentConfidence | None = None
    source_snapshot_id: str | None = None
    source_document_ids: list[str] | None = None
    source_refs: list[str] | None = None
    extraction_run_id: str | None = None
    tool_slug: str | None = None
    source_model: str | None = None
    prompt_version: str | None = None
    extracted_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
