"""
Authenticated account lifecycle routes.

These endpoints describe the current principal, not the owner workspace. Keep
them mounted at `/v1/auth/*` even though some responses include linked business
metadata for post-login bootstrapping.
"""

from fastapi import APIRouter, Depends, HTTPException
from shared_layer.exceptions import api_handler

from api.v1.auth.dependencies import get_auth_service, get_current_user
from models.identity.auth import ChangePasswordRequest, SuccessResponse, UpdateProfileRequest
from services.auth_service import AuthService

router = APIRouter()


@router.get(
    "/me",
    summary="Get current user",
    description="Get current user profile and associated business.",
)
@api_handler()
async def get_me(
    current_user: dict = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    """Return the authenticated principal plus bootstrap account metadata."""
    result = service.get_current_user(current_user["sub"])

    if not result:
        raise HTTPException(
            status_code=404,
            detail={"code": "USER_NOT_FOUND", "message": "User not found"},
        )

    return {"success": True, "data": result}


@router.put(
    "/profile",
    summary="Update profile",
    description="Update current user's profile information.",
)
@api_handler()
async def update_profile(
    request: UpdateProfileRequest,
    current_user: dict = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    """Update identity-owned user profile fields."""
    result = await service.update_profile(current_user["sub"], request)

    if not result["success"]:
        error = result["error"]
        if error["code"] == "PHONE_EXISTS":
            raise HTTPException(status_code=409, detail=error)
        raise HTTPException(status_code=400, detail=error)

    return result


@router.delete(
    "/me",
    summary="Delete current account",
    description="Soft-delete the current user account and linked business workspace.",
)
@api_handler()
async def delete_me(
    current_user: dict = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    """Soft-delete the authenticated user account and linked workspace."""
    result = await service.delete_account(current_user["sub"])

    if not result["success"]:
        error = result["error"]
        if error["code"] == "USER_NOT_FOUND":
            raise HTTPException(status_code=404, detail=error)
        raise HTTPException(status_code=400, detail=error)

    return result


@router.post(
    "/change-password",
    response_model=SuccessResponse,
    summary="Change password",
    description="Change password (requires current password).",
)
@api_handler()
async def change_password(
    request: ChangePasswordRequest,
    current_user: dict = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    """Change the authenticated user's password after checking the current one."""
    result = await service.change_password(current_user["sub"], request)

    if not result["success"]:
        error = result["error"]
        if error["code"] == "INVALID_PASSWORD":
            raise HTTPException(status_code=400, detail=error)
        raise HTTPException(status_code=400, detail=error)

    return result
