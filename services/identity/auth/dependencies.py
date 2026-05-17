# ruff: noqa: F401
"""Authentication Service.

Handles user registration, login, token management, and password operations.
Uses shared_layer for logging and follows OmInsights patterns.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

import bcrypt
import jwt
from shared_layer.logging import StructuredLogger

from config.settings import Settings
from models.identity.auth import (
    ChangePasswordRequest,
    LoginRequest,
    RegisterUserRequest,
    UpdateProfileRequest,
)
from models.identity.entities import OTPCode, RefreshSession, User, UserRole, UserStatus
from repositories.business_profile import BusinessRepository
from repositories.identity import (
    OTPRepository,
    SessionRepository,
    UserRepository,
)
from security.jwt_provider import JWTProvider
from services.common.exceptions import (
    ConflictServiceError,
    ForbiddenServiceError,
    NotFoundServiceError,
    RateLimitedServiceError,
    ServiceDomainError,
    UnauthorizedServiceError,
)
from services.identity.ports import EmailPort

logger = StructuredLogger.get_logger("business-service")

# Internal workflow slices intentionally import private helpers from here.
__all__ = [name for name in globals() if not name.startswith("__")]
