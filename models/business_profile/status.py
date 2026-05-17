"""Business lifecycle status API models.

Status transitions are uncommon but security-sensitive, so their request and
response contracts live away from broader profile DTOs.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from models.business_profile.entities import BusinessStatus


class ChangeStatusRequest(BaseModel):
    """
    Request to change business status.

    Status transitions follow the lifecycle:
    draft → active, active → suspended, suspended → active.
    Legacy status values are accepted only for existing records.
    """

    model_config = ConfigDict(
        json_schema_extra={"example": {"new_status": "active", "reason": "Profile complete and ready"}}
    )

    new_status: BusinessStatus = Field(
        ..., description="Target status. Primary lifecycle is draft→active and active/suspended transitions."
    )
    reason: Optional[str] = Field(None, description="Reason for status change (required for suspension)")


class ChangeStatusResponse(BaseModel):
    """Response after status change."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_id": "sharma_advisory_hyd_001",
                "previous_status": "draft",
                "new_status": "active",
                "changed_at": "2025-01-15T11:00:00Z",
                "message": "Business is active. Your AI assistant is ready.",
            }
        }
    )

    business_id: str
    previous_status: BusinessStatus
    new_status: BusinessStatus
    changed_at: datetime
    message: str
