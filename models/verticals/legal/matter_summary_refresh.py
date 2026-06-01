"""Legal matter intelligence refresh contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MatterAISummaryRefreshMode = Literal[
    "no_new_sources",
    "initial_retry_required",
    "delta_aware_refresh",
]


class LegalMatterIntelligenceRefreshRequest(BaseModel):
    """User-triggered Legal intelligence brief refresh request."""

    model_config = ConfigDict(str_strip_whitespace=True)

    include_research: bool = False


class LegalMatterResearchRecommendation(BaseModel):
    """Backend-owned recommendation for optional legal research refresh."""

    model_config = ConfigDict(str_strip_whitespace=True)

    show_option: bool = False
    strength: Literal["none", "suggest", "strong"] = "none"
    reason_codes: list[str] = Field(default_factory=list)
    headline: str | None = None
    last_researched_at: Any = None


class MatterAISummaryRefreshStatus(BaseModel):
    """User-triggered intelligence brief refresh status response."""

    model_config = ConfigDict(str_strip_whitespace=True)

    refresh_status: Literal[
        "queued",
        "pending",
        "completed",
        "failed",
        "no_new_sources",
        "evidence_pending",
        "initial_import_settling",
        "initial_import_material_ready",
    ]
    latest_summary_id: str | None = None
    summary_id: str | None = None
    base_summary_id: str | None = None
    source_delta_count: int = 0
    source_change_types: list[str] = Field(default_factory=list)
    can_refresh: bool = False
    refresh_mode: MatterAISummaryRefreshMode = "no_new_sources"
    generation_mode: Literal["initial", "delta_aware_refresh"] | None = None
    research_policy: Literal["bounded_research", "reuse_existing", "refresh_research", "no_research"] | None = None
    brief_source_status: Literal[
        "clean",
        "refresh_available",
        "refresh_required",
        "evidence_pending",
        "initial_import_settling",
        "initial_import_material_ready",
    ] = "clean"
    source_delta_summary: dict[str, Any] = Field(default_factory=dict)
    research_recommendation: dict[str, Any] = Field(default_factory=dict)
    brief_change_summary: dict[str, Any] | None = None
    court_signal_count: int = 0
    highest_signal_severity: str | None = None
    reviewable_source_delta_count: int = 0
