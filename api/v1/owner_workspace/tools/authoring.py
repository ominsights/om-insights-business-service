"""Shared custom-tool authoring guards.

Custom tool create/update/publish/delete routes are beta-gated at the HTTP edge
because the setting is deployment policy, not tool-domain business state. Keep
this helper lightweight so draft and published route modules can share the same
rejection shape without importing each other.
"""

from fastapi import HTTPException, status
from shared_layer.logging import StructuredLogger

from config.settings import get_settings

logger = StructuredLogger.get_logger("business-service")


def ensure_custom_tool_authoring_enabled(operation: str, current_user: dict) -> None:
    """Reject custom-tool mutations unless the deployment explicitly enables them."""
    if get_settings().is_custom_tool_authoring_enabled:
        return

    logger.info(
        "Custom tool mutation rejected because authoring is disabled",
        component="CustomToolRoutes",
        operation=operation,
        user_id=current_user.get("sub"),
        business_id=current_user.get("business_id"),
    )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "CUSTOM_TOOL_AUTHORING_DISABLED",
            "message": "Custom tool authoring is paused for beta while the tool boundary is hardened.",
        },
    )
