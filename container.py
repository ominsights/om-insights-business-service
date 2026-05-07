"""
Unified Dependency Container.

Single source of truth for all service dependencies.
One MongoDB connection, one container, lazy initialization.

Lambda-friendly: no work done at import time, everything
is created on first access and reused across warm invocations.
"""

from functools import lru_cache
from typing import Optional

from config.settings import Settings, get_settings
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

logger=StructuredLogger.get_logger("business-service")


class Container:
	"""
	Unified container for all service dependencies.

	Uses lazy initialization — nothing is created until first access.
	Singleton MongoDB connection is shared across all services.
	"""
	
	def __init__(self, settings: Settings):
		self.settings=settings
		self._mongodb: Optional[MongoDBAdapter]=None
		
		# Repositories
		self._business_repo=None
		self._user_repo=None
		self._session_repo=None
		self._otp_repo=None
		self._tool_request_repo=None
		self._custom_tool_repo=None
		self._custom_tool_draft_repo=None
		self._chat_session_repo=None
		self._knowledge_base_repo=None
		self._turn_signal_repo=None
		self._document_repo=None
		self._project_repo=None
		
		# Services
		self._auth_service=None
		self._registration_service=None
		self._profile_service=None
		self._status_service=None
		self._tool_service=None
		self._tool_request_service=None
		self._document_service=None
		self._project_service=None
		self._custom_tool_service=None
		self._knowledge_base_service=None
		self._turn_signal_service=None
		self._tool_catalog_service=None
		self._chat_session_service=None
		
		# Adapters
		self._email_adapter=None
		self._context_engine_adapter=None
		self._mcp_server_adapter=None
	
	# ── Infrastructure ────────────────────────────────────────────────
	
	@property
	def mongodb(self) -> MongoDBAdapter:
		if self._mongodb is None:
			self._mongodb=MongoDBAdapter(
				mongo_uri=self.settings.mongodb_uri,
				db_name=self.settings.mongodb_database,
				auto_create_indexes=self.settings.should_auto_create_mongodb_indexes,
			)
		return self._mongodb
	
	# ── Adapters ──────────────────────────────────────────────────────
	
	@property
	def email_adapter(self):
		if self._email_adapter is None:
			from adapters.email_adapter import EmailAdapter
			self._email_adapter=EmailAdapter(self.settings)
		return self._email_adapter

	@property
	def context_engine_adapter(self):
		if self._context_engine_adapter is None:
			from adapters.context_engine_adapter import ContextEngineAdapter
			self._context_engine_adapter=ContextEngineAdapter(self.settings)
		return self._context_engine_adapter

	@property
	def mcp_server_adapter(self):
		if self._mcp_server_adapter is None:
			from adapters.mcp_server_adapter import McpServerAdapter
			self._mcp_server_adapter=McpServerAdapter(self.settings)
		return self._mcp_server_adapter
	
	# ── Repositories ──────────────────────────────────────────────────
	
	@property
	def business_repo(self):
		if self._business_repo is None:
			from repositories.business_repository import BusinessRepository
			self._business_repo=BusinessRepository(self.mongodb, collection_name=self.settings.businesses_collection, )
		return self._business_repo
	
	@property
	def user_repo(self):
		if self._user_repo is None:
			from repositories.user_repository import UserRepository
			self._user_repo=UserRepository(self.mongodb, collection_name=self.settings.users_collection, )
		return self._user_repo
	
	@property
	def session_repo(self):
		if self._session_repo is None:
			from repositories.user_repository import SessionRepository
			self._session_repo=SessionRepository(self.mongodb, collection_name=self.settings.sessions_collection, )
		return self._session_repo
	
	@property
	def otp_repo(self):
		if self._otp_repo is None:
			from repositories.user_repository import OTPRepository
			self._otp_repo=OTPRepository(self.mongodb, collection_name=self.settings.otp_codes_collection, )
		return self._otp_repo
	
	@property
	def tool_request_repo(self):
		if self._tool_request_repo is None:
			from repositories.tool_request_repository import ToolRequestRepository
			self._tool_request_repo=ToolRequestRepository(self.mongodb)
		return self._tool_request_repo
	
	@property
	def knowledge_base_repo(self):
		if self._knowledge_base_repo is None:
			from repositories.knowledge_base_repository import KnowledgeBaseRepository
			self._knowledge_base_repo=KnowledgeBaseRepository(self.mongodb)
		return self._knowledge_base_repo
	
	@property
	def custom_tool_repo(self):
		if self._custom_tool_repo is None:
			from repositories.custom_tool_repository import CustomToolRepository
			self._custom_tool_repo=CustomToolRepository(self.mongodb)
		return self._custom_tool_repo

	@property
	def custom_tool_draft_repo(self):
		if self._custom_tool_draft_repo is None:
			from repositories.custom_tool_draft_repository import CustomToolDraftRepository
			self._custom_tool_draft_repo=CustomToolDraftRepository(self.mongodb)
		return self._custom_tool_draft_repo

	@property
	def chat_session_repo(self):
		if self._chat_session_repo is None:
			from repositories.chat_session_repository import ChatSessionRepository
			self._chat_session_repo=ChatSessionRepository(self.mongodb)
		return self._chat_session_repo

	@property
	def turn_signal_repo(self):
		if self._turn_signal_repo is None:
			from repositories.turn_signal_repository import TurnSignalRepository
			self._turn_signal_repo=TurnSignalRepository(
				self.mongodb,
				collection_name=self.settings.turn_signals_collection,
				ttl_days=self.settings.turn_signals_ttl_days,
			)
		return self._turn_signal_repo
	
	@property
	def document_repo(self):
		if self._document_repo is None:
			from repositories.document_repository import DocumentRepository
			self._document_repo=DocumentRepository(self.mongodb)
		return self._document_repo
	
	@property
	def project_repo(self):
		if self._project_repo is None:
			from repositories.project_repository import ProjectRepository
			self._project_repo=ProjectRepository(self.mongodb)
		return self._project_repo
	
	# ── Services ──────────────────────────────────────────────────────
	
	@property
	def auth_service(self):
		if self._auth_service is None:
			from services.auth_service import AuthService
			self._auth_service=AuthService(user_repo=self.user_repo, session_repo=self.session_repo,
				otp_repo=self.otp_repo, email_adapter=self.email_adapter, settings=self.settings,
				business_repo=self.business_repo, )
		return self._auth_service
	
	@property
	def registration_service(self):
		if self._registration_service is None:
			from services.registration_service import RegistrationService
			self._registration_service=RegistrationService(business_repo=self.business_repo, )
		return self._registration_service
	
	@property
	def profile_service(self):
		if self._profile_service is None:
			from services.profile_service import ProfileService
			self._profile_service=ProfileService(self.business_repo)
		return self._profile_service
	
	@property
	def status_service(self):
		if self._status_service is None:
			from services.status_service import StatusService
			self._status_service=StatusService(self.business_repo)
		return self._status_service
	
	@property
	def tool_service(self):
		if self._tool_service is None:
			from services.tool_service import ToolService
			self._tool_service=ToolService(self.business_repo,
				custom_tool_authoring_enabled=self.settings.is_custom_tool_authoring_enabled)
		return self._tool_service
	
	@property
	def tool_request_service(self):
		if self._tool_request_service is None:
			from services.tool_request_service import ToolRequestService
			self._tool_request_service=ToolRequestService(tool_request_repo=self.tool_request_repo,
				business_repo=self.business_repo, )
		return self._tool_request_service
	
	@property
	def document_service(self):
		if self._document_service is None:
			from services.document_service import DocumentService
			self._document_service=DocumentService(document_repo=self.document_repo, settings=self.settings,
				context_engine_adapter=self.context_engine_adapter, )
		return self._document_service
	
	@property
	def project_service(self):
		if self._project_service is None:
			from services.project_service import ProjectService
			self._project_service=ProjectService(project_repo=self.project_repo, document_repo=self.document_repo,
				document_service=self.document_service, )
		return self._project_service
	
	@property
	def custom_tool_service(self):
		if self._custom_tool_service is None:
			from services.custom_tool_service import CustomToolService
			self._custom_tool_service=CustomToolService(repo=self.custom_tool_repo,
				draft_repo=self.custom_tool_draft_repo,
				settings=self.settings,
				mcp_server_url=self.settings.mcp_server_url,
				mcp_server_adapter=self.mcp_server_adapter, )
		return self._custom_tool_service
	
	@property
	def knowledge_base_service(self):
		if self._knowledge_base_service is None:
			from services.knowledge_base_service import KnowledgeBaseService
			self._knowledge_base_service=KnowledgeBaseService(repo=self.knowledge_base_repo, settings=self.settings,
				max_entries=getattr(self.settings, 'max_kb_entries_per_business', 50),
				context_engine_adapter=self.context_engine_adapter, )
		return self._knowledge_base_service

	@property
	def turn_signal_service(self):
		if self._turn_signal_service is None:
			from services.turn_signal_service import TurnSignalService
			self._turn_signal_service=TurnSignalService(
				repo=self.turn_signal_repo,
				kb_repo=self.knowledge_base_repo,
			)
		return self._turn_signal_service
	
	@property
	def tool_catalog_service(self):
		if self._tool_catalog_service is None:
			from services.tool_catalog_service import ToolCatalogService
			self._tool_catalog_service=ToolCatalogService(self.mongodb.client["mcp-server"])
		return self._tool_catalog_service

	@property
	def chat_session_service(self):
		if self._chat_session_service is None:
			from services.chat_session_service import ChatSessionService
			self._chat_session_service=ChatSessionService(repo=self.chat_session_repo, document_repo=self.document_repo)
		return self._chat_session_service


@lru_cache
def get_container() -> Container:
	"""Get singleton container. Survives Lambda warm starts."""
	return Container(get_settings())
