"""
Dependency injection for API routes.

Provides service instances to route handlers.
Uses shared_layer for MongoDB adapter and logging.

SIMPLIFIED FLOW (Jan 2026):
- Email OTP for verification
- Business goes active immediately after registration
"""

import sys
sys.path.insert(0, '..')

from functools import lru_cache

from config.settings import Settings, get_settings
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from repositories.business_repository import BusinessRepository
from services.registration_service import RegistrationService
from services.profile_service import ProfileService
from services.status_service import StatusService
from services.tool_service import ToolService
from services.tool_request_service import ToolRequestService
from services.document_service import DocumentService
from repositories.tool_request_repository import ToolRequestRepository


class ServiceContainer:
    """
    Container for all service dependencies.
    
    Uses lazy initialization to avoid creating connections
    until they're actually needed.
    """
    
    _instance = None
    
    def __init__(self, settings: Settings):
        self.settings = settings
        self._mongodb = None
        self._business_repo = None
        self._registration_service = None
        self._profile_service = None
        self._status_service = None
        self._tool_service = None
        self._tool_request_repo = None
        self._tool_request_service = None
        self._document_service = None

    @property
    def mongodb(self) -> MongoDBAdapter:
        if self._mongodb is None:
            self._mongodb = MongoDBAdapter(
                mongo_uri=self.settings.mongodb_uri,
                db_name=self.settings.mongodb_database,
            )
        return self._mongodb

    @property
    def business_repo(self) -> BusinessRepository:
        if self._business_repo is None:
            self._business_repo = BusinessRepository(
                self.mongodb,
                collection_name=self.settings.businesses_collection,
            )
        return self._business_repo

    @property
    def registration_service(self) -> RegistrationService:
        if self._registration_service is None:
            self._registration_service = RegistrationService(
                business_repo=self.business_repo,
            )
        return self._registration_service

    @property
    def profile_service(self) -> ProfileService:
        if self._profile_service is None:
            self._profile_service = ProfileService(self.business_repo)
        return self._profile_service

    @property
    def status_service(self) -> StatusService:
        if self._status_service is None:
            self._status_service = StatusService(
                business_repo=self.business_repo,
            )
        return self._status_service

    @property
    def tool_service(self) -> ToolService:
        if self._tool_service is None:
            self._tool_service = ToolService(self.business_repo)
        return self._tool_service

    @property
    def tool_request_repo(self) -> ToolRequestRepository:
        if self._tool_request_repo is None:
            self._tool_request_repo = ToolRequestRepository(
                self.mongodb,
                collection_name="tool_requests"
            )
        return self._tool_request_repo

    @property
    def tool_request_service(self) -> ToolRequestService:
        if self._tool_request_service is None:
            self._tool_request_service = ToolRequestService(
                tool_request_repo=self.tool_request_repo,
                business_repo=self.business_repo
            )
        return self._tool_request_service

    @property
    def document_service(self) -> DocumentService:
        if self._document_service is None:
            self._document_service = DocumentService(
                mongodb_client=self.mongodb,
                settings=self.settings
            )
        return self._document_service


@lru_cache
def get_container() -> ServiceContainer:
    """Get the singleton service container."""
    settings = get_settings()
    return ServiceContainer(settings)


def get_services() -> ServiceContainer:
    """Dependency for FastAPI routes."""
    return get_container()


def get_registration_service() -> RegistrationService:
    """Get registration service."""
    return get_container().registration_service


def get_profile_service() -> ProfileService:
    """Get profile service."""
    return get_container().profile_service


def get_status_service() -> StatusService:
    """Get status service."""
    return get_container().status_service


def get_tool_service() -> ToolService:
    """Get tool service."""
    return get_container().tool_service


def get_tool_request_service() -> ToolRequestService:
    """Get tool request service."""
    return get_container().tool_request_service


def get_document_service() -> DocumentService:
    """Get document service."""
    return get_container().document_service
