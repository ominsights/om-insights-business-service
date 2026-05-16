"""Internal service-to-service dependencies.

These dependencies are only for routes under `api/v1/internal/*` or internal
KB routes. Public user/admin/auth dependencies live beside their own routes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import Header, HTTPException, status

from security.internal_service_auth import (
    INTERNAL_SERVICE_KEY_HEADER,
    InternalServiceAuthError,
    require_internal_service_request,
)

if TYPE_CHECKING:
    from services.sessions.turn_signal_service import TurnSignalService


async def verify_internal_service_key(
    x_internal_service_key: str = Header(default="", alias=INTERNAL_SERVICE_KEY_HEADER),
) -> None:
    """Protect Context Engine -> Business Service internal routes."""
    try:
        require_internal_service_request(
            {INTERNAL_SERVICE_KEY_HEADER: x_internal_service_key}
        )
    except InternalServiceAuthError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Unauthorized"},
        )


def get_turn_signal_service() -> "TurnSignalService":
    """Provide TurnSignalService for internal analytics ingestion routes."""
    from container import get_container

    return get_container().turn_signal_service
