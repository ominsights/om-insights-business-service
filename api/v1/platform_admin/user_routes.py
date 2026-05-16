"""Platform-admin user management routes.

These endpoints are for OmInsights internal operators managing platform users.
Business-owner profile endpoints live under `/v1/auth/*` and `/v1/businesses/*`.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.auth.dependencies import get_current_admin
from api.v1.platform_admin.dependencies import get_platform_admin_user_service
from services.platform_admin.platform_admin_service import PlatformAdminUserService

logger = StructuredLogger.get_logger("business-service")

router = APIRouter(prefix="/admin/users", tags=["platform-admin-users"])


@router.get("", summary="List all users (Platform admin)")
@api_handler()
async def list_all_users(
    page: int = 1,
    page_size: int = 20,
    role: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    current_admin: dict = Depends(get_current_admin),
    service: PlatformAdminUserService = Depends(get_platform_admin_user_service),
):
    """List platform users with admin-only filters."""
    result = service.list_users(
        role=role, status=status, search=search, page=page, page_size=page_size
    )
    logger.info(
        "Platform admin listed users",
        admin_id=current_admin["sub"],
        total=result["pagination"]["total"],
    )
    return {"success": True, "data": result}


@router.post("/{user_id}/suspend", summary="Suspend user (Platform admin)")
@api_handler()
async def suspend_user(
    user_id: str,
    current_admin: dict = Depends(get_current_admin),
    service: PlatformAdminUserService = Depends(get_platform_admin_user_service),
):
    """Suspend one platform user account."""
    if not service.suspend_user(user_id):
        raise HTTPException(
            status_code=404,
            detail={"code": "USER_NOT_FOUND", "message": "User not found"},
        )
    logger.info(
        "Platform admin suspended user", admin_id=current_admin["sub"], user_id=user_id
    )
    return {"success": True, "message": f"User {user_id} has been suspended"}
