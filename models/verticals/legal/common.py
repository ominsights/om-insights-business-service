"""Shared Legal vertical support models.

These models are reused across Legal workflows but are not route-specific DTOs.
They provide source-backed lifecycle, extraction-run, and coverage metadata.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from models.verticals.legal.enums import (
    LegalCaseLifecycleConfidence,
    LegalCaseLifecycleDeadlineStatus,
    LegalCaseLifecycleState,
    LegalCaseLifecycleUrgency,
    LegalDispositionKind,
)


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


class AIExtractionRun(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    run_id: str
    matter_id: str
    business_id: str
    tool_slug: str
    document_ids: list[str] = Field(default_factory=list)
    idempotency_key: str
    plan_code: str | None = None
    token_budget: int
    actual_tokens: int | None = None
    cost_units: int | None = None
    status: Literal["pending", "queued", "started", "completed", "partial", "failed", "superseded", "skipped"]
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
