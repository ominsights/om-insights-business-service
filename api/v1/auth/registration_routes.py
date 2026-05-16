"""
Auth registration and OTP verification routes.

These endpoints create and verify the user identity. Business registration lives
under the owner account package because it creates the tenant workspace after a
user already exists.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from shared_layer.exceptions import api_handler

from api.v1.auth.dependencies import get_auth_service
from api.v1.auth.service_errors import raise_auth_http_error
from models.identity.auth import (
    AuthResponse,
    RegisterUserRequest,
    ResendOTPRequest,
    VerifyUserOTPRequest,
)
from services.common.exceptions import ServiceDomainError
from services.identity.auth_service import AuthService

router = APIRouter()


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register new user",
    description="Create a new user account. OTP will be sent to phone for verification.",
)
@api_handler()
async def register(
    request: RegisterUserRequest,
    service: AuthService = Depends(get_auth_service),
):
    """Create a pending user account and send the verification OTP."""
    try:
        return await service.register(request)
    except ServiceDomainError as exc:
        raise_auth_http_error(exc)


@router.post(
    "/verify-otp",
    summary="Verify OTP",
    description="Verify account with OTP sent to email or phone.",
)
@api_handler()
async def verify_otp(
    request: VerifyUserOTPRequest,
    service: AuthService = Depends(get_auth_service),
):
    """Verify the email OTP that activates a newly registered account."""
    if not request.email:
        raise HTTPException(
            status_code=400,
            detail={"code": "EMAIL_REQUIRED", "message": "Email is required"},
        )

    try:
        return await service.verify_otp(email=request.email, otp=request.otp)
    except ServiceDomainError as exc:
        raise_auth_http_error(exc)


@router.post(
    "/resend-otp",
    summary="Resend OTP",
    description="Request a new OTP via email or phone (rate limited to 3 per hour).",
)
@api_handler()
async def resend_otp(
    request: ResendOTPRequest,
    service: AuthService = Depends(get_auth_service),
):
    """Request a replacement verification OTP for the registered email."""
    if not request.email:
        raise HTTPException(
            status_code=400,
            detail={"code": "EMAIL_REQUIRED", "message": "Email is required"},
        )

    try:
        return await service.resend_otp(email=request.email)
    except ServiceDomainError as exc:
        raise_auth_http_error(exc)
