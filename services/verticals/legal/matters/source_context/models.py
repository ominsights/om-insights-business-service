"""Internal models and constants for Legal brief source-context decisions.

This package is the source-ledger policy layer for Matter Intelligence. It
does not decide court truth; Problem 3 source-view diffing does that. Its job is
to answer a narrower product question: would the current AI brief tell a stale
or incomplete story if the lawyer relied on it now?
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION = "legal_brief_source_fingerprint_v1"

LegalBriefSourceType = Literal[
    "court_snapshot",
    "uploaded_document",
    "lawyer_note",
    "hearing_outcome",
    "representation_context",
]

LegalBriefSourceChangeClass = Literal[
    "source_added",
    "source_removed",
    "content_changed",
    "context_changed",
    "processing_enriched",
    "initial_import_settling",
    "initial_import_material_ready",
    "court_record_changed",
    "evidence_pending",
    "quiet_metadata_changed",
    "policy_reclassified",
]

LegalBriefSourceStatus = Literal[
    "clean",
    "refresh_available",
    "refresh_required",
    "evidence_pending",
    "initial_import_settling",
    "initial_import_material_ready",
]

REFRESH_RELEVANT_CHANGE_CLASSES = {
    "source_added",
    "source_removed",
    "content_changed",
    "context_changed",
    "processing_enriched",
    "initial_import_material_ready",
    "court_record_changed",
    "policy_reclassified",
}


class LegalBriefSourceDeltaSummary(BaseModel):
    """Deterministic count summary for the brief refresh attention surface."""

    model_config = ConfigDict(str_strip_whitespace=True)

    headline: str = "Brief is current."
    attention_level: Literal["none", "info", "action"] = "none"
    primary_change_type: str | None = None
    added_count: int = 0
    removed_count: int = 0
    content_changed_count: int = 0
    context_changed_count: int = 0
    processing_enriched_count: int = 0
    initial_import_settling_count: int = 0
    initial_import_material_ready_count: int = 0
    quiet_count: int = 0
    court_signal_count: int = 0


class LegalBriefSourceFingerprint(BaseModel):
    """Canonical source fingerprint stored in the source ledger manifest."""

    model_config = ConfigDict(str_strip_whitespace=True)

    source_id: str
    source_type: LegalBriefSourceType
    source_hash: str
    change_relevant_hash: str
    content_hash: str | None = None
    context_hash: str | None = None
    processing_hash: str | None = None
    display_hash: str | None = None
    fingerprint_version: str = LEGAL_BRIEF_SOURCE_FINGERPRINT_VERSION
    source_role: str | None = None
    title: str | None = None
    linked_at: Any = None
    updated_at: Any = None
    metadata: dict[str, Any] = Field(default_factory=dict)


def empty_source_delta_summary() -> dict[str, Any]:
    """Return the JSON shape Angular can rely on even when nothing changed."""

    return LegalBriefSourceDeltaSummary().model_dump(mode="json")
