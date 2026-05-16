"""Shared HTTP helpers for Legal vertical routes."""

from typing import Annotated

from fastapi import HTTPException, Path, status

from adapters.verticals.legal.exceptions import LegalProviderError
from api.v1.billing.dependencies import BusinessModeScope
from api.verticals.legal.dependencies import LegalScope
from models.verticals.legal import MatterStatus
from services.verticals.legal.policies.matter_status_policy import (
    activates_matter_capacity,
    counts_against_active_matter_limit,
    is_system_managed_matter_status,
)

OPAQUE_ID_PATH_PATTERN = r"^[A-Za-z0-9_-]{3,96}$"
MatterId = Annotated[str, Path(pattern=OPAQUE_ID_PATH_PATTERN)]
ActionId = Annotated[str, Path(pattern=OPAQUE_ID_PATH_PATTERN)]
ChangeId = Annotated[str, Path(pattern=OPAQUE_ID_PATH_PATTERN)]
PacketId = Annotated[str, Path(pattern=OPAQUE_ID_PATH_PATTERN)]
DocumentId = Annotated[str, Path(pattern=OPAQUE_ID_PATH_PATTERN)]
TimelineEventId = Annotated[str, Path(pattern=OPAQUE_ID_PATH_PATTERN)]


def business_mode_scope(scope: LegalScope) -> BusinessModeScope:
    """Build the entitlement scope from trusted Legal route scope."""
    return BusinessModeScope.from_user(
        scope.user, business_id=scope.business_id, user_id=scope.user_id
    )


def reject_system_managed_matter_status(
    status_value: MatterStatus | str | None,
) -> None:
    """Reject route requests that attempt to set a plan-managed matter status."""
    if not is_system_managed_matter_status(status_value):
        return
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={
            "code": "SYSTEM_MANAGED_MATTER_STATUS",
            "message": "This matter status is managed by plan enforcement.",
        },
    )


def provider_http_exception(exc: LegalProviderError) -> HTTPException:
    """Translate safe Legal provider/domain errors into FastAPI errors."""
    detail = {
        "code": exc.code,
        "message": exc.message,
        "provider": exc.provider,
    }
    if exc.retry_after_seconds is not None:
        detail["retry_after_seconds"] = exc.retry_after_seconds
    return HTTPException(status_code=exc.status_code, detail=detail)


__all__ = [
    "ActionId",
    "ChangeId",
    "DocumentId",
    "MatterId",
    "OPAQUE_ID_PATH_PATTERN",
    "PacketId",
    "TimelineEventId",
    "activates_matter_capacity",
    "business_mode_scope",
    "counts_against_active_matter_limit",
    "is_system_managed_matter_status",
    "provider_http_exception",
    "reject_system_managed_matter_status",
]
