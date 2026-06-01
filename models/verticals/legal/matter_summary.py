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
LegalMatterAISummaryGenerationMode = Literal["initial", "delta_aware_refresh"]
LegalMatterAISummaryResearchPolicy = Literal[
    "bounded_research",
    "reuse_existing",
    "refresh_research",
    "no_research",
]
LegalMatterAISummaryRefreshReason = Literal[
    "initial_import",
    "manual_refresh",
    "manual_initial_retry",
    "manual_research_refresh",
]
LegalMatterIntelligenceRunStatus = Literal["none", "queued", "pending", "completed", "failed"]
LegalMatterUserNoticeSeverity = Literal["info", "warning", "high"]
LegalMatterUserNoticeAction = Literal["retry", "wait", "review_sources", "none"]


class LegalMatterAISummaryRecord(BaseModel):
    """Stored AI summary generated after a Legal matter import."""

    model_config = ConfigDict(str_strip_whitespace=True)

    summary_id: str
    business_id: str
    matter_id: str
    source_snapshot_id: str | None = None
    summary_source_hash: str
    summary_input_hash: str = ""
    idempotency_key: str
    status: LegalMatterAISummaryStatus
    generation_mode: LegalMatterAISummaryGenerationMode = "initial"
    research_policy: LegalMatterAISummaryResearchPolicy = "bounded_research"
    base_summary_id: str | None = None
    source_manifest: dict[str, Any] = Field(default_factory=dict)
    change_log: list[dict[str, Any]] = Field(default_factory=list)
    brief_change_summary: dict[str, Any] = Field(default_factory=dict)
    refresh_reason: LegalMatterAISummaryRefreshReason = "initial_import"
    summary_sections: dict[str, Any] = Field(default_factory=dict)
    research_results: dict[str, Any] = Field(default_factory=dict)
    research_manifest: dict[str, Any] = Field(default_factory=dict)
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


class LegalMatterIntelligenceItem(BaseModel):
    """One lawyer-facing item inside the matter intelligence brief."""

    model_config = ConfigDict(str_strip_whitespace=True)

    text: str
    label: str | None = None
    detail: str | None = None
    severity: str | None = None
    source_refs: list[dict[str, Any] | str] = Field(default_factory=list)
    stable_key: str | None = None
    resolution_status: str | None = None
    why_it_matters: str | None = None
    source_label: str | None = None
    source_url: str | None = None
    provider: str | None = None
    display_rank: int | None = None
    below_display_cap: bool = False
    display_reason: str | None = None
    change_status: str | None = None
    change_reason: str | None = None
    changed_at: datetime | None = None
    resolved_at: datetime | None = None
    resolved_reason: str | None = None
    resolved_source_refs: list[dict[str, Any] | str] = Field(default_factory=list)


class LegalMatterIntelligenceSource(BaseModel):
    """Display-safe source reference for the matter intelligence brief."""

    model_config = ConfigDict(str_strip_whitespace=True)

    label: str
    type: str | None = None
    source_id: str | None = None
    locator: str | None = None
    url: str | None = None


class LegalMatterUserNotice(BaseModel):
    """Browser-safe Legal trust notice.

    Raw worker, Context Engine, MCP, schema, and parser diagnostics are stored in
    repository rows or metadata. This model is the public copy boundary.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    code: str
    severity: LegalMatterUserNoticeSeverity = "info"
    message: str
    action: LegalMatterUserNoticeAction = "none"


class LegalMatterIntelligenceAuthority(BaseModel):
    """One authority card shaped for a lawyer-facing research memo."""

    model_config = ConfigDict(str_strip_whitespace=True)

    title: str
    citation: str | None = None
    court: str | None = None
    ratio: str | None = None
    applies_to_matter: str | None = None
    provider: str | None = None
    source_label: str | None = None
    source_url: str | None = None
    display_rank: int | None = None


class LegalMatterIntelligenceChange(BaseModel):
    """Lawyer-facing explanation of one accepted summary change."""

    model_config = ConfigDict(str_strip_whitespace=True)

    section: str
    operation: str | None = None
    stable_key: str | None = None
    reason: str | None = None
    source_refs: list[dict[str, Any] | str] = Field(default_factory=list)


class LegalMatterIntelligenceChangeSummary(BaseModel):
    """Compact display summary for the latest generated brief version."""

    model_config = ConfigDict(str_strip_whitespace=True)

    update_scope: str | None = None
    headline: str | None = None
    total_changes: int = 0
    risk_changes: int = 0
    attention_changes: int = 0
    issue_changes: int = 0
    source_ref_changes: int = 0
    no_safe_changes: bool = False
    no_safe_changes_message: str | None = None
    changed_sections: list[str] = Field(default_factory=list)
    stable_sections_preserved: list[str] = Field(default_factory=list)


class LegalMatterIntelligenceBrief(BaseModel):
    """UI-facing Legal matter intelligence summary, not a raw repository row."""

    model_config = ConfigDict(str_strip_whitespace=True)

    summary_id: str
    matter_id: str
    generated_at: datetime | None = None
    generation_mode: LegalMatterAISummaryGenerationMode
    refresh_reason: LegalMatterAISummaryRefreshReason
    one_line_takeaway: str | None = None
    current_position: str | None = None
    client_position: str | None = None
    case_overview: str | None = None
    key_issues: list[LegalMatterIntelligenceItem] = Field(default_factory=list)
    risks_to_watch: list[LegalMatterIntelligenceItem] = Field(default_factory=list)
    lawyer_attention_points: list[LegalMatterIntelligenceItem] = Field(default_factory=list)
    missing_materials: list[LegalMatterIntelligenceItem] = Field(default_factory=list)
    authorities_to_verify: list[LegalMatterIntelligenceItem] = Field(default_factory=list)
    authority_cards: list[LegalMatterIntelligenceAuthority] = Field(default_factory=list)
    supporting_law: str | None = None
    checked_material_summary: list[str] = Field(default_factory=list)
    sources_checked: list[LegalMatterIntelligenceSource] = Field(default_factory=list)
    change_log: list[LegalMatterIntelligenceChange] = Field(default_factory=list)
    change_summary: LegalMatterIntelligenceChangeSummary = Field(default_factory=LegalMatterIntelligenceChangeSummary)
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    source_count: int = 0


class LegalMatterIntelligenceStatus(BaseModel):
    """Current run state for the matter intelligence brief surface."""

    model_config = ConfigDict(str_strip_whitespace=True)

    run_status: LegalMatterIntelligenceRunStatus = "none"
    latest_summary_id: str | None = None
    active_summary_id: str | None = None
    active_run_status: LegalMatterIntelligenceRunStatus | None = None
    failure_notice: LegalMatterUserNotice | None = None
    refresh_failure_notice: LegalMatterUserNotice | None = None
    refresh_failed_at: datetime | None = None
    queued_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime | None = None


class LegalMatterIntelligenceResponse(BaseModel):
    """Complete UI read model for the Legal matter intelligence brief."""

    model_config = ConfigDict(str_strip_whitespace=True)

    brief: LegalMatterIntelligenceBrief | None = None
    status: LegalMatterIntelligenceStatus
    refresh: dict[str, Any] = Field(default_factory=dict)
