"""Legal change-signal models.

Change signals represent provider-detected changes that need lawyer review.
They are intentionally separate from timeline events, which are court history.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ReviewLegalChangeSignalRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    reviewed: bool = True
    review_note: str | None = Field(default=None, max_length=1000)


class LegalChangeSignalResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    change_id: str
    matter_id: str
    business_id: str
    change_kind: str
    title: str
    description: str | None = None
    detected_at: datetime
    source_type: str
    source_ref: str | None = None
    source_snapshot_id: str | None = None
    previous_value: Any | None = None
    new_value: Any | None = None
    trust_state: str
    severity: str = "medium"
    urgency: str = "informational"
    materiality_score: int = 50
    reason_codes: list[str] = Field(default_factory=list)
    action_hint: str | None = None
    review_by: str | None = None
    source_refs: list[str] = Field(default_factory=list)
    resolution_key: str | None = None
    is_new_since_last_review: bool
    reviewed_at: datetime | None = None
    reviewed_by: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
