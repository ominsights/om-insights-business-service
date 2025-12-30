"""
Auth Dependencies.

Provides dependency injection for auth routes.
Uses shared_layer for MongoDB adapter and logging.
"""

import sys
sys.path.insert(0, '..')

from functools import lru_cache
from typing import Optional

from fastapi import Depends, HTTPException, status, Header

from config.settings import Settings, get_settings
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from adapters.gupshup_adapter import GupshupAdapter
from adapters.email_adapter import EmailAdapter
from repositories.user_repository import UserRepository, SessionRepository, OTPRepository
from services.auth_service import AuthService

logger = StructuredLogger.get_logger("business-service")


class AuthContainer:
    """Container for auth service dependencies."""
    
    _instance = None
    
    def __init__(self, settings: Settings):
        self.settings = settings
        self._mongodb = None
        self._gupshup = None
        self._user_repo = None
        self._session_repo = None
        self._otp_repo = None
        self._auth_service = None

    @property
    def mongodb(self) -> MongoDBAdapter:
        if self._mongodb is None:
            self._mongodb = MongoDBAdapter(
                mongo_uri=self.settings.mongodb_uri,
                db_name=self.settings.mongodb_database,
            )
        return self._mongodb

    @property
    def gupshup(self) -> GupshupAdapter:
        if self._gupshup is None:
            self._gupshup = GupshupAdapter(self.settings)
        return self._gupshup

    @property
    def email_adapter(self) -> EmailAdapter:
        if not hasattr(self, '_email_adapter') or self._email_adapter is None:
            self._email_adapter = EmailAdapter(self.settings)
        return self._email_adapter

    @property
    def user_repo(self) -> UserRepository:
        if self._user_repo is None:
            self._user_repo = UserRepository(
                self.mongodb,
                collection_name=self.settings.users_collection
            )
        return self._user_repo

    @property
    def session_repo(self) -> SessionRepository:
        if self._session_repo is None:
            self._session_repo = SessionRepository(
                self.mongodb,
                collection_name=self.settings.sessions_collection
            )
        return self._session_repo

    @property
    def otp_repo(self) -> OTPRepository:
        if self._otp_repo is None:
            self._otp_repo = OTPRepository(
                self.mongodb,
                collection_name=self.settings.otp_codes_collection
            )
        return self._otp_repo

    @property
    def auth_service(self) -> AuthService:
        if self._auth_service is None:
            self._auth_service = AuthService(
                user_repo=self.user_repo,
                session_repo=self.session_repo,
                otp_repo=self.otp_repo,
                gupshup=self.gupshup,
                email_adapter=self.email_adapter,
                settings=self.settings,
            )
        return self._auth_service


@lru_cache
def get_auth_container() -> AuthContainer:
    """Get singleton auth container."""
    settings = get_settings()
    return AuthContainer(settings)


def get_auth_service() -> AuthService:
    """Get auth service instance."""
    return get_auth_container().auth_service


async def get_current_user(
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> dict:
    """
    Dependency to get current authenticated user from JWT token.
    
    Extracts and validates the Bearer token from Authorization header.
    Returns the decoded token payload containing user info.
    """
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "MISSING_TOKEN",
                "message": "Authorization header is required"
            },
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    # Extract token from "Bearer <token>"
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "INVALID_TOKEN_FORMAT",
                "message": "Invalid authorization header format"
            },
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    token = parts[1]
    
    # Validate token
    auth_service = get_auth_service()
    payload = auth_service.validate_access_token(token)
    
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "INVALID_TOKEN",
                "message": "Invalid or expired token"
            },
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    return payload


async def get_current_admin(
    current_user: dict = Depends(get_current_user),
) -> dict:
    """
    Dependency to ensure current user is an admin.
    """
    if current_user.get("role") not in ["admin", "super_admin"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "NOT_ADMIN",
                "message": "Admin access required"
            }
        )
    return current_user
