"""Legal matter source packet and ledger models."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MatterSourceType = Literal[
    "court_snapshot",
    "uploaded_document",
    "lawyer_note",
    "hearing_outcome",
    "representation_context",
]


class MatterSourceLedgerEntry(BaseModel):
    """Durable source fingerprint for one matter-owned input."""

    model_config = ConfigDict(str_strip_whitespace=True)

    ledger_entry_id: str
    business_id: str
    matter_id: str
    source_type: MatterSourceType
    source_id: str
    source_role: str | None = None
    title: str | None = None
    source_hash: str
    change_relevant_hash: str | None = None
    content_hash: str | None = None
    context_hash: str | None = None
    processing_hash: str | None = None
    display_hash: str | None = None
    fingerprint_version: str | None = None
    linked_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class MatterSourceRef(BaseModel):
    """Canonical source reference emitted by Legal AI workflows."""

    model_config = ConfigDict(str_strip_whitespace=True)

    type: str
    source_id: str
    locator: str | None = None
    label: str | None = None


class MatterSourcePacket(BaseModel):
    """Reusable Legal AI input contract for summary, obligations, and readiness."""

    model_config = ConfigDict(str_strip_whitespace=True)

    matter_id: str
    core_matter_facts: dict[str, Any] = Field(default_factory=dict)
    base_summary: dict[str, Any] = Field(default_factory=dict)
    source_delta: dict[str, Any] = Field(default_factory=dict)
    source_manifest: dict[str, Any] = Field(default_factory=dict)
    source_coverage: dict[str, Any] = Field(default_factory=dict)
    trust_states: dict[str, Any] = Field(default_factory=dict)
    reference_context: dict[str, Any] = Field(default_factory=dict)
