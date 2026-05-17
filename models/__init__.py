"""Business Service model namespace.

Most callers should import from the focused subpackages below, for example
``models.business_profile.profile`` or ``models.tools.custom_tools``. This top-level
namespace keeps only the long-standing convenience exports used by older code.

Mental model:
- `core`: shared response/provenance helpers.
- `identity`: users, refresh sessions, auth/account DTOs.
- `business_profile`: tenant business profile and registration DTOs.
- `knowledge_base`, `tools`, `chat_sessions`, `ask_ai`: owner workspace contracts by
  product surface.
- `billing_entitlements`: billing, entitlement, usage, and plan contracts.
- `verticals`: domain-specific contracts such as Legal.

Do not recreate a catch-all request/response file here. Put new Pydantic models
beside the route/service surface that owns the contract.
"""

from models.business_profile import (
    Business,
    BusinessResponse,
    BusinessStatus,
    ChangeStatusRequest,
    Contact,
    Location,
    RegisterBusinessRequest,
    RegisterBusinessResponse,
    ToolConfig,
    UpdateBusinessRequest,
)
from models.core.provenance import ContentProvenance
from models.identity import (
    AuthResponse,
    ChangePasswordRequest,
    LoginRequest,
    OTPCode,
    RefreshSession,
    RegisterUserRequest,
    UpdateProfileRequest,
    User,
    UserResponse,
    UserRole,
    UserStatus,
)
from models.tools.config import ToolConfigRequest, ToolsResponse

__all__ = [
    "Business",
    "BusinessStatus",
    "Location",
    "Contact",
    "ToolConfig",
    "User",
    "UserRole",
    "UserStatus",
    "RefreshSession",
    "OTPCode",
    "RegisterBusinessRequest",
    "RegisterBusinessResponse",
    "UpdateBusinessRequest",
    "BusinessResponse",
    "ChangeStatusRequest",
    "ToolConfigRequest",
    "ToolsResponse",
    "RegisterUserRequest",
    "LoginRequest",
    "UserResponse",
    "AuthResponse",
    "ChangePasswordRequest",
    "UpdateProfileRequest",
    "ContentProvenance",
]
