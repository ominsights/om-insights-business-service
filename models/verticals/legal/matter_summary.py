"""Legal matter AI summary persistence contracts.

The generated summary is Legal-owned durable state. Context Engine may produce
the artifact, but chat memory and CE checkpoints must not become the product
source of truth for a matter summary.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

LegalMatterAISummaryStatus = Literal["pending", "completed", "failed", "stale", "superseded"]
LegalMatterAISummaryGenerationMode = Literal["initial", "enrichment", "court_refresh"]
LegalMatterAISummaryRefreshReason = Literal[
    "initial_import",
    "summary_enrichment",
    "court_snapshot_changed",
    "manual_research_refresh",
]


class LegalMatterAISummaryRecord(BaseModel):
    """Stored AI summary generated after a Legal matter import."""

    model_config = ConfigDict(str_strip_whitespace=True)

    summary_id: str
    business_id: str
    matter_id: str
    source_snapshot_id: str | None = None
    source_normalized_hash: str
    summary_input_hash: str = ""
    idempotency_key: str
    status: LegalMatterAISummaryStatus
    generation_mode: LegalMatterAISummaryGenerationMode = "initial"
    base_summary_id: str | None = None
    source_delta_hash: str | None = None
    source_manifest: dict[str, Any] = Field(default_factory=dict)
    change_log: list[dict[str, Any]] = Field(default_factory=list)
    patch_history: list[dict[str, Any]] = Field(default_factory=list)
    source_signal_hints: dict[str, Any] = Field(default_factory=dict)
    refresh_reason: LegalMatterAISummaryRefreshReason = "initial_import"
    summary_sections: dict[str, Any] = Field(default_factory=dict)
    research_results: dict[str, Any] = Field(default_factory=dict)
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    model_metadata: dict[str, Any] = Field(default_factory=dict)
    failure_reason: str | None = None
    generated_by: str | None = None
    supersedes_summary_id: str | None = None
    queued_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    stale_at: datetime | None = None
    superseded_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
