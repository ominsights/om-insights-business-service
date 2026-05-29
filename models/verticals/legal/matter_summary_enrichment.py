"""Legal matter summary enrichment contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SummaryPatchOperation = Literal["upsert", "resolve", "add_ref", "remove_ref"]
SummaryPatchSection = Literal["risk_flags", "lawyer_attention_points", "source_refs", "key_issues"]
MatterAISummaryRefreshMode = Literal[
    "no_new_sources",
    "enrichment",
    "court_refresh_required",
    "initial_retry_required",
    "research_refresh_suggested",
]


class MatterAISummaryPatchOperation(BaseModel):
    """One LLM-proposed patch operation before deterministic BS application."""

    model_config = ConfigDict(str_strip_whitespace=True)

    operation: SummaryPatchOperation
    section: SummaryPatchSection
    stable_key: str | None = Field(default=None, max_length=240)
    value: Any
    reason: str = Field(min_length=1, max_length=800)
    source_refs: list[dict[str, Any] | str] = Field(default_factory=list)


class MatterAISummaryPatch(BaseModel):
    """Patch artifact returned by the MCP enrichment tool."""

    model_config = ConfigDict(str_strip_whitespace=True)

    base_summary_id: str
    patch_operations: list[MatterAISummaryPatchOperation] = Field(default_factory=list)
    preserved_sections: list[str] = Field(default_factory=list)
    change_log: list[dict[str, Any]] = Field(default_factory=list)
    source_signal_hints: dict[str, Any] = Field(default_factory=dict)
    warnings: list[dict[str, Any]] = Field(default_factory=list)


class MatterAISummaryRefreshStatus(BaseModel):
    """User-triggered summary refresh status response."""

    model_config = ConfigDict(str_strip_whitespace=True)

    refresh_status: Literal[
        "queued",
        "pending",
        "completed",
        "failed",
        "no_new_sources",
        "court_refresh_required",
        "research_refresh_suggested",
    ]
    latest_summary_id: str | None = None
    summary_id: str | None = None
    base_summary_id: str | None = None
    source_delta_count: int = 0
    source_change_types: list[str] = Field(default_factory=list)
    can_refresh: bool = False
    refresh_mode: MatterAISummaryRefreshMode = "no_new_sources"
    brief_source_status: Literal["clean", "refresh_available", "refresh_required", "evidence_pending"] = "clean"
    source_delta_summary: dict[str, Any] = Field(default_factory=dict)
    court_signal_count: int = 0
    highest_signal_severity: str | None = None
    reviewable_source_delta_count: int = 0
