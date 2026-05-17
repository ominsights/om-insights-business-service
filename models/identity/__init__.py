"""Identity and authentication model package.

Entity models live in ``entities`` while auth/account request DTOs live in
``auth``. This mirrors the route split between account identity and sessions.

Use this package for "who is the user, how do they authenticate, and what token
or profile shape do routes return?" Business profile data belongs in
`models.business_profile`; Ask AI conversation content belongs in `models.chat_sessions`.
"""

from models.identity.auth import (
    AuthErrorResponse,
    AuthResponse,
    ChangePasswordRequest,
    ErrorDetail,
    ForgotPasswordRequest,
    LoginRequest,
    RefreshTokenRequest,
    RefreshTokenResponse,
    RegisterUserRequest,
    ResendOTPRequest,
    ResetPasswordRequest,
    SuccessResponse,
    UpdateProfileRequest,
    UserResponse,
    VerifyUserOTPRequest,
)
from models.identity.entities import OTPCode, RefreshSession, User, UserRole, UserStatus

__all__ = [
    "User",
    "UserRole",
    "UserStatus",
    "RefreshSession",
    "OTPCode",
    "RegisterUserRequest",
    "UserResponse",
    "AuthResponse",
    "LoginRequest",
    "RefreshTokenRequest",
    "RefreshTokenResponse",
    "VerifyUserOTPRequest",
    "ResendOTPRequest",
    "ChangePasswordRequest",
    "ForgotPasswordRequest",
    "ResetPasswordRequest",
    "UpdateProfileRequest",
    "SuccessResponse",
    "ErrorDetail",
    "AuthErrorResponse",
]
