"""Shared API response helpers.

Only generic response shapes belong here. Product or route-specific response
contracts should stay beside the domain that owns them.
"""

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict, Field


class ErrorResponse(BaseModel):
    """Standard error response."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "error": "validation_error",
                "message": "Invalid phone number format",
                "details": {"field": "phone", "value": "12345"},
            }
        }
    )

    error: str = Field(..., description="Error type (e.g., validation_error, not_found, unauthorized)")
    message: str = Field(..., description="Human-readable error message")
    details: Optional[Dict[str, Any]] = Field(None, description="Additional error details")


class HealthResponse(BaseModel):
    """Health check response."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "status": "healthy",
                "service": "business-service",
                "version": "1.0.0",
                "timestamp": "2025-01-15T10:30:00Z",
            }
        }
    )

    status: str = Field(default="healthy", description="Service health status")
    service: str = Field(default="business-service", description="Service name")
    version: str = Field(default="1.0.0", description="Service version")
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc), description="Current server timestamp"
    )
