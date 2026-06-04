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

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class MatterAISummaryRefreshStatus(BaseModel):
    """User-triggered intelligence brief refresh status response."""

    model_config = ConfigDict(str_strip_whitespace=True)

    refresh_status: Literal[
        "queued",
        "pending",
        "completed",
        "failed",
        "no_new_sources",
        "brief_update_available",
        "source_text_pending",
        "initial_import_settling",
    ]
    latest_summary_id: str | None = None
    summary_id: str | None = None
    base_summary_id: str | None = None
    source_delta_count: int = 0
    source_change_types: list[str] = Field(default_factory=list)
    can_refresh: bool = False
    refresh_mode: MatterAISummaryRefreshMode = "no_new_sources"
    generation_mode: Literal["initial", "delta_aware_refresh"] | None = None
    research_policy: Literal["bounded_research", "reuse_existing", "no_research"] | None = None
    brief_source_status: Literal[
        "clean",
        "brief_update_available",
        "source_text_pending",
        "initial_import_settling",
    ] = "clean"
    source_delta_summary: dict[str, Any] = Field(default_factory=dict)
    brief_change_summary: dict[str, Any] | None = None
    court_signal_count: int = 0
    highest_signal_severity: str | None = None
    brief_update_source_count: int = 0
    brief_update_score: int = 0
    brief_update_reason_codes: list[str] = Field(default_factory=list)
