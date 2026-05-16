"""Business Service model namespace.

Most callers should import from the focused subpackages below, for example
``models.business.profile`` or ``models.tools.custom_tools``. This top-level
namespace keeps only the long-standing convenience exports used by older code.

Mental model:
- `core`: shared response/provenance helpers.
- `identity`: users, sessions, auth/account DTOs.
- `business`: tenant business profile and registration DTOs.
- `knowledge_base`, `tools`, `sessions`, `query`: owner workspace contracts by
  product surface.
- `business_mode`: billing, entitlement, usage, and plan contracts.
- `verticals`: domain-specific contracts such as Legal.

Do not recreate a catch-all request/response file here. Put new Pydantic models
beside the route/service surface that owns the contract.
"""

from models.business import (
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
    RegisterUserRequest,
    Session,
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
    "Session",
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
