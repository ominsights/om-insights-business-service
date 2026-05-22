"""Legal matter summary enrichment contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SummaryPatchOperation = Literal["append"]
SummaryPatchSection = Literal["risk_flags", "lawyer_attention_points", "source_refs", "key_issues"]


class MatterAISummaryPatchOperation(BaseModel):
    """One LLM-proposed patch operation before deterministic BS application."""

    model_config = ConfigDict(str_strip_whitespace=True)

    operation: SummaryPatchOperation
    section: SummaryPatchSection
    value: Any
    reason: str = Field(min_length=1, max_length=800)
    source_refs: list[dict[str, Any] | str] = Field(default_factory=list)


class MatterAISummaryPatch(BaseModel):
    """Patch artifact returned by the MCP enrichment tool."""

    model_config = ConfigDict(str_strip_whitespace=True)

    schema_version: str = "matter_ai_summary_patch.v1"
    base_summary_id: str
    patch_operations: list[MatterAISummaryPatchOperation] = Field(default_factory=list)
    preserved_sections: list[str] = Field(default_factory=list)
    change_log: list[dict[str, Any]] = Field(default_factory=list)
    source_signal_hints: dict[str, Any] = Field(default_factory=dict)
    warnings: list[dict[str, Any]] = Field(default_factory=list)


class MatterAISummaryRefreshStatus(BaseModel):
    """User-triggered summary refresh status response."""

    model_config = ConfigDict(str_strip_whitespace=True)

    refresh_status: Literal["queued", "pending", "completed", "failed", "no_new_sources"]
    latest_summary_id: str | None = None
    summary_id: str | None = None
    base_summary_id: str | None = None
    new_source_count: int = 0
    new_source_types: list[str] = Field(default_factory=list)
    can_refresh: bool = False
