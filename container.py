"""
Unified Dependency Container.

Single source of truth for all service dependencies.
One MongoDB connection, one container, lazy initialization.

Lambda-friendly: no work done at import time, everything
is created on first access and reused across warm invocations.
"""

from datetime import datetime, timezone
from functools import lru_cache
from typing import Optional

from config.settings import Settings, get_settings
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class Container:
    """
    Unified container for all service dependencies.

    Uses lazy initialization — nothing is created until first access.
    Singleton MongoDB connection is shared across all services.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self._mongodb: Optional[MongoDBAdapter] = None

        # Repositories
        self._business_repo = None
        self._user_repo = None
        self._session_repo = None
        self._otp_repo = None
        self._tool_request_repo = None
        self._custom_tool_repo = None

        # Services
        self._auth_service = None
        self._registration_service = None
        self._profile_service = None
        self._status_service = None
        self._tool_service = None
        self._tool_request_service = None
        self._document_service = None
        self._project_service = None
        self._custom_tool_service = None

        # Adapters
        self._email_adapter = None

    # ── Infrastructure ────────────────────────────────────────────────

    @property
    def mongodb(self) -> MongoDBAdapter:
        if self._mongodb is None:
            self._mongodb = MongoDBAdapter(
                mongo_uri=self.settings.mongodb_uri,
                db_name=self.settings.mongodb_database,
            )
        return self._mongodb

    # ── Adapters ──────────────────────────────────────────────────────

    @property
    def email_adapter(self):
        if self._email_adapter is None:
            from adapters.email_adapter import EmailAdapter
            self._email_adapter = EmailAdapter(self.settings)
        return self._email_adapter

    # ── Repositories ──────────────────────────────────────────────────

    @property
    def business_repo(self):
        if self._business_repo is None:
            from repositories.business_repository import BusinessRepository
            self._business_repo = BusinessRepository(
                self.mongodb,
                collection_name=self.settings.businesses_collection,
            )
        return self._business_repo

    @property
    def user_repo(self):
        if self._user_repo is None:
            from repositories.user_repository import UserRepository
            self._user_repo = UserRepository(
                self.mongodb,
                collection_name=self.settings.users_collection,
            )
        return self._user_repo

    @property
    def session_repo(self):
        if self._session_repo is None:
            from repositories.user_repository import SessionRepository
            self._session_repo = SessionRepository(
                self.mongodb,
                collection_name=self.settings.sessions_collection,
            )
        return self._session_repo

    @property
    def otp_repo(self):
        if self._otp_repo is None:
            from repositories.user_repository import OTPRepository
            self._otp_repo = OTPRepository(
                self.mongodb,
                collection_name=self.settings.otp_codes_collection,
            )
        return self._otp_repo

    @property
    def tool_request_repo(self):
        if self._tool_request_repo is None:
            from repositories.tool_request_repository import ToolRequestRepository
            self._tool_request_repo = ToolRequestRepository(self.mongodb)
        return self._tool_request_repo

    @property
    def custom_tool_repo(self):
        if self._custom_tool_repo is None:
            from repositories.custom_tool_repository import CustomToolRepository
            self._custom_tool_repo = CustomToolRepository(self.mongodb)
        return self._custom_tool_repo

    # ── Services ──────────────────────────────────────────────────────

    @property
    def auth_service(self):
        if self._auth_service is None:
            from services.auth_service import AuthService
            self._auth_service = AuthService(
                user_repo=self.user_repo,
                session_repo=self.session_repo,
                otp_repo=self.otp_repo,
                email_adapter=self.email_adapter,
                settings=self.settings,
            )
        return self._auth_service

    @property
    def registration_service(self):
        if self._registration_service is None:
            from services.registration_service import RegistrationService
            self._registration_service = RegistrationService(
                business_repo=self.business_repo,
            )
        return self._registration_service

    @property
    def profile_service(self):
        if self._profile_service is None:
            from services.profile_service import ProfileService
            self._profile_service = ProfileService(self.business_repo)
        return self._profile_service

    @property
    def status_service(self):
        if self._status_service is None:
            from services.status_service import StatusService
            self._status_service = StatusService(self.business_repo)
        return self._status_service

    @property
    def tool_service(self):
        if self._tool_service is None:
            from services.tool_service import ToolService
            self._tool_service = ToolService(self.business_repo)
        return self._tool_service

    @property
    def tool_request_service(self):
        if self._tool_request_service is None:
            from services.tool_request_service import ToolRequestService
            self._tool_request_service = ToolRequestService(
                tool_request_repo=self.tool_request_repo,
                business_repo=self.business_repo,
            )
        return self._tool_request_service

    @property
    def document_service(self):
        if self._document_service is None:
            from services.document_service import DocumentService
            self._document_service = DocumentService(
                mongodb_client=self.mongodb,
                settings=self.settings,
            )
        return self._document_service

    @property
    def project_service(self):
        if self._project_service is None:
            from services.project_service import ProjectService
            self._project_service = ProjectService(
                mongodb_client=self.mongodb,
            )
        return self._project_service

    @property
    def custom_tool_service(self):
        if self._custom_tool_service is None:
            from services.custom_tool_service import CustomToolService
            self._custom_tool_service = CustomToolService(
                repo=self.custom_tool_repo,
                max_tools=self.settings.max_custom_tools_per_business,
            )
        return self._custom_tool_service


@lru_cache
def get_container() -> Container:
    """Get singleton container. Survives Lambda warm starts."""
    return Container(get_settings())
