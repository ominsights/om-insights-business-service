"""
Authenticated account lifecycle routes.

These endpoints describe the current principal, not the owner workspace. Keep
them mounted at `/v1/auth/*` even though some responses include linked business
metadata for post-login bootstrapping.
"""

from fastapi import APIRouter, Depends, HTTPException
from shared_layer.exceptions import api_handler

from api.v1.auth.dependencies import get_auth_service, get_current_user
from api.v1.auth.service_errors import raise_auth_http_error
from models.identity.auth import ChangePasswordRequest, SuccessResponse, UpdateProfileRequest
from services.common.exceptions import ServiceDomainError
from services.identity.auth_service import AuthService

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
    try:
        return await service.update_profile(current_user["sub"], request)
    except ServiceDomainError as exc:
        raise_auth_http_error(exc)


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
    try:
        result = await service.delete_account(current_user["sub"])
    except ServiceDomainError as exc:
        raise_auth_http_error(exc)
    if isinstance(result, dict) and result.get("success") is False:
        error = result.get("error") if isinstance(result.get("error"), dict) else {}
        raise HTTPException(
            status_code=404 if error.get("code") == "USER_NOT_FOUND" else 400,
            detail={
                "code": error.get("code") or "ACCOUNT_DELETE_FAILED",
                "message": error.get("message") or "Account deletion failed",
            },
        )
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
    try:
        return await service.change_password(current_user["sub"], request)
    except ServiceDomainError as exc:
        raise_auth_http_error(exc)
