"""
Unified Dependency Container.

Single source of truth for all service dependencies.
One MongoDB connection, one container, lazy initialization.

Lambda-friendly: no work done at import time, everything
is created on first access and reused across warm invocations.
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING, Optional

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

from config.settings import Settings, get_settings

if TYPE_CHECKING:
    from adapters.payments.razorpay_adapter import RazorpayAdapter
    from repositories.business_mode import (
        AccessGrantRepository,
        BillingProfileRepository,
        CheckoutIntentRepository,
        EnterpriseInquiryRepository,
        InvoiceRecordRepository,
        PaymentRecordRepository,
        PlanChangeRequestRepository,
        PlanConfigRepository,
        RateLimitRepository,
        ResourceCountRepository,
        SubscriptionRepository,
        UsageEventRepository,
        UsageSummaryRepository,
        WebhookEventRepository,
    )
    from repositories.common import OutboxEventRepository
    from services.business_mode.capacity_service import CapacityEnforcementService
    from services.business_mode.entitlement_service import EntitlementService
    from services.business_mode.payment_service import PaymentService
    from services.business_mode.plan_service import PlanService
    from services.business_mode.rate_limit_service import RateLimitService
    from services.business_mode.resource_counter_service import (
        BusinessModeResourceCounterService,
    )
    from services.business_mode.subscription_service import SubscriptionService
    from services.business_mode.usage_service import UsageService
    from services.common.outbox_service import OutboxService
    from services.platform_admin.platform_admin_service import (
        PlatformAdminBusinessService,
        PlatformAdminUserService,
    )
    from services.query.query_proxy_service import QueryProxyService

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
        self._tool_catalog_repo = None
        self._custom_tool_repo = None
        self._custom_tool_draft_repo = None
        self._chat_session_repo = None
        self._knowledge_base_repo = None
        self._turn_signal_repo = None
        self._document_repo = None
        self._project_repo = None
        self._business_mode_plan_config_repo = None
        self._business_mode_subscription_repo = None
        self._business_mode_access_grant_repo = None
        self._business_mode_usage_event_repo = None
        self._business_mode_usage_summary_repo = None
        self._business_mode_resource_count_repo = None
        self._business_mode_rate_limit_repo = None
        self._business_mode_checkout_intent_repo = None
        self._business_mode_payment_record_repo = None
        self._business_mode_billing_profile_repo = None
        self._business_mode_invoice_record_repo = None
        self._business_mode_webhook_event_repo = None
        self._business_mode_plan_change_request_repo = None
        self._business_mode_enterprise_inquiry_repo = None
        self._outbox_event_repo = None

        # Services
        self._auth_service = None
        self._registration_service = None
        self._profile_service = None
        self._status_service = None
        self._tool_service = None
        self._tool_request_service = None
        self._document_service = None
        self._document_processing_trigger_service = None
        self._project_service = None
        self._custom_tool_service = None
        self._knowledge_base_service = None
        self._turn_signal_service = None
        self._tool_catalog_service = None
        self._chat_session_service = None
        self._query_proxy_service = None
        self._platform_admin_business_service = None
        self._platform_admin_user_service = None
        self._business_mode_plan_service = None
        self._business_mode_usage_service = None
        self._business_mode_rate_limit_service = None
        self._business_mode_resource_counter_service = None
        self._business_mode_capacity_enforcement_service = None
        self._business_mode_entitlement_service = None
        self._business_mode_subscription_service = None
        self._business_mode_payment_service = None
        self._outbox_service = None

        # Adapters
        self._email_adapter = None
        self._context_engine_adapter = None
        self._mcp_server_adapter = None
        self._document_storage_adapter = None
        self._file_processing_adapter = None
        self._razorpay_adapter = None

    # ── Infrastructure ────────────────────────────────────────────────

    @property
    def mongodb(self) -> MongoDBAdapter:
        if self._mongodb is None:
            self._mongodb = MongoDBAdapter(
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

            self._email_adapter = EmailAdapter(self.settings)
        return self._email_adapter

    @property
    def context_engine_adapter(self):
        if self._context_engine_adapter is None:
            from adapters.context_engine_adapter import ContextEngineAdapter

            self._context_engine_adapter = ContextEngineAdapter(self.settings)
        return self._context_engine_adapter

    @property
    def mcp_server_adapter(self):
        if self._mcp_server_adapter is None:
            from adapters.mcp_server_adapter import McpServerAdapter

            self._mcp_server_adapter = McpServerAdapter(self.settings)
        return self._mcp_server_adapter

    @property
    def document_storage_adapter(self):
        """Raw document storage transport for local files and S3."""
        if self._document_storage_adapter is None:
            from adapters.document_storage_adapter import DocumentStorageAdapter

            self._document_storage_adapter = DocumentStorageAdapter(self.settings)
        return self._document_storage_adapter

    @property
    def file_processing_adapter(self):
        """Outbound handoff adapter for document parsing/chunking."""
        if self._file_processing_adapter is None:
            from adapters.file_processing_adapter import FileProcessingAdapter

            self._file_processing_adapter = FileProcessingAdapter(self.settings)
        return self._file_processing_adapter

    @property
    def razorpay_adapter(self) -> "RazorpayAdapter":
        """Payment provider adapter for Business Mode checkout/webhooks."""
        if self._razorpay_adapter is None:
            from adapters.payments.razorpay_adapter import RazorpayAdapter

            self._razorpay_adapter = RazorpayAdapter(
                key_id=self.settings.razorpay_key_id,
                key_secret=self.settings.razorpay_key_secret,
                webhook_secret=self.settings.razorpay_webhook_secret,
                is_test_mode=self.settings.razorpay_test_mode,
                checkout_expiry_minutes=self.settings.payment_order_expiry_minutes,
            )
        return self._razorpay_adapter

    # ── Repositories ──────────────────────────────────────────────────

    @property
    def business_repo(self):
        if self._business_repo is None:
            from repositories.business_profile import BusinessRepository

            self._business_repo = BusinessRepository(
                self.mongodb,
                collection_name=self.settings.businesses_collection,
            )
        return self._business_repo

    @property
    def user_repo(self):
        if self._user_repo is None:
            from repositories.identity import UserRepository

            self._user_repo = UserRepository(
                self.mongodb,
                collection_name=self.settings.users_collection,
            )
        return self._user_repo

    @property
    def session_repo(self):
        if self._session_repo is None:
            from repositories.identity import SessionRepository

            self._session_repo = SessionRepository(
                self.mongodb,
                collection_name=self.settings.sessions_collection,
            )
        return self._session_repo

    @property
    def otp_repo(self):
        if self._otp_repo is None:
            from repositories.identity import OTPRepository

            self._otp_repo = OTPRepository(
                self.mongodb,
                collection_name=self.settings.otp_codes_collection,
            )
        return self._otp_repo

    @property
    def tool_request_repo(self):
        if self._tool_request_repo is None:
            from repositories.tools import ToolRequestRepository

            self._tool_request_repo = ToolRequestRepository(self.mongodb)
        return self._tool_request_repo

    @property
    def tool_catalog_repo(self):
        if self._tool_catalog_repo is None:
            from repositories.tools import ToolCatalogRepository

            self._tool_catalog_repo = ToolCatalogRepository(self.mongodb)
        return self._tool_catalog_repo

    @property
    def knowledge_base_repo(self):
        if self._knowledge_base_repo is None:
            from repositories.knowledge_base import KnowledgeBaseRepository

            self._knowledge_base_repo = KnowledgeBaseRepository(self.mongodb)
        return self._knowledge_base_repo

    @property
    def custom_tool_repo(self):
        if self._custom_tool_repo is None:
            from repositories.tools import CustomToolRepository

            self._custom_tool_repo = CustomToolRepository(self.mongodb)
        return self._custom_tool_repo

    @property
    def custom_tool_draft_repo(self):
        if self._custom_tool_draft_repo is None:
            from repositories.tools import (
                CustomToolDraftRepository,
            )

            self._custom_tool_draft_repo = CustomToolDraftRepository(self.mongodb)
        return self._custom_tool_draft_repo

    @property
    def chat_session_repo(self):
        if self._chat_session_repo is None:
            from repositories.sessions import ChatSessionRepository

            self._chat_session_repo = ChatSessionRepository(self.mongodb)
        return self._chat_session_repo

    @property
    def turn_signal_repo(self):
        if self._turn_signal_repo is None:
            from repositories.sessions import TurnSignalRepository

            self._turn_signal_repo = TurnSignalRepository(
                self.mongodb,
                collection_name=self.settings.turn_signals_collection,
                ttl_days=self.settings.turn_signals_ttl_days,
            )
        return self._turn_signal_repo

    @property
    def document_repo(self):
        if self._document_repo is None:
            from repositories.documents import DocumentRepository

            self._document_repo = DocumentRepository(self.mongodb)
        return self._document_repo

    @property
    def project_repo(self):
        if self._project_repo is None:
            from repositories.documents import ProjectRepository

            self._project_repo = ProjectRepository(self.mongodb)
        return self._project_repo

    # ── Business Mode repositories ────────────────────────────────────

    @property
    def business_mode_plan_config_repo(self) -> "PlanConfigRepository":
        if self._business_mode_plan_config_repo is None:
            from repositories.business_mode import PlanConfigRepository

            self._business_mode_plan_config_repo = PlanConfigRepository(self.mongodb)
        return self._business_mode_plan_config_repo

    @property
    def business_mode_subscription_repo(self) -> "SubscriptionRepository":
        if self._business_mode_subscription_repo is None:
            from repositories.business_mode import SubscriptionRepository

            self._business_mode_subscription_repo = SubscriptionRepository(self.mongodb)
        return self._business_mode_subscription_repo

    @property
    def business_mode_access_grant_repo(self) -> "AccessGrantRepository":
        if self._business_mode_access_grant_repo is None:
            from repositories.business_mode import AccessGrantRepository

            self._business_mode_access_grant_repo = AccessGrantRepository(self.mongodb)
        return self._business_mode_access_grant_repo

    @property
    def business_mode_usage_event_repo(self) -> "UsageEventRepository":
        if self._business_mode_usage_event_repo is None:
            from repositories.business_mode import UsageEventRepository

            self._business_mode_usage_event_repo = UsageEventRepository(self.mongodb)
        return self._business_mode_usage_event_repo

    @property
    def business_mode_usage_summary_repo(self) -> "UsageSummaryRepository":
        if self._business_mode_usage_summary_repo is None:
            from repositories.business_mode import UsageSummaryRepository

            self._business_mode_usage_summary_repo = UsageSummaryRepository(self.mongodb)
        return self._business_mode_usage_summary_repo

    @property
    def business_mode_resource_count_repo(self) -> "ResourceCountRepository":
        if self._business_mode_resource_count_repo is None:
            from repositories.business_mode import ResourceCountRepository

            self._business_mode_resource_count_repo = ResourceCountRepository(self.mongodb)
        return self._business_mode_resource_count_repo

    @property
    def business_mode_rate_limit_repo(self) -> "RateLimitRepository":
        if self._business_mode_rate_limit_repo is None:
            from repositories.business_mode import RateLimitRepository

            self._business_mode_rate_limit_repo = RateLimitRepository(self.mongodb)
        return self._business_mode_rate_limit_repo

    @property
    def business_mode_checkout_intent_repo(self) -> "CheckoutIntentRepository":
        if self._business_mode_checkout_intent_repo is None:
            from repositories.business_mode import (
                CheckoutIntentRepository,
            )

            self._business_mode_checkout_intent_repo = CheckoutIntentRepository(self.mongodb)
        return self._business_mode_checkout_intent_repo

    @property
    def business_mode_payment_record_repo(self) -> "PaymentRecordRepository":
        if self._business_mode_payment_record_repo is None:
            from repositories.business_mode import (
                PaymentRecordRepository,
            )

            self._business_mode_payment_record_repo = PaymentRecordRepository(self.mongodb)
        return self._business_mode_payment_record_repo

    @property
    def business_mode_billing_profile_repo(self) -> "BillingProfileRepository":
        if self._business_mode_billing_profile_repo is None:
            from repositories.business_mode import (
                BillingProfileRepository,
            )

            self._business_mode_billing_profile_repo = BillingProfileRepository(self.mongodb)
        return self._business_mode_billing_profile_repo

    @property
    def business_mode_invoice_record_repo(self) -> "InvoiceRecordRepository":
        if self._business_mode_invoice_record_repo is None:
            from repositories.business_mode import (
                InvoiceRecordRepository,
            )

            self._business_mode_invoice_record_repo = InvoiceRecordRepository(self.mongodb)
        return self._business_mode_invoice_record_repo

    @property
    def business_mode_webhook_event_repo(self) -> "WebhookEventRepository":
        if self._business_mode_webhook_event_repo is None:
            from repositories.business_mode import (
                WebhookEventRepository,
            )

            self._business_mode_webhook_event_repo = WebhookEventRepository(self.mongodb)
        return self._business_mode_webhook_event_repo

    @property
    def business_mode_plan_change_request_repo(self) -> "PlanChangeRequestRepository":
        if self._business_mode_plan_change_request_repo is None:
            from repositories.business_mode import (
                PlanChangeRequestRepository,
            )

            self._business_mode_plan_change_request_repo = PlanChangeRequestRepository(self.mongodb)
        return self._business_mode_plan_change_request_repo

    @property
    def business_mode_enterprise_inquiry_repo(self) -> "EnterpriseInquiryRepository":
        if self._business_mode_enterprise_inquiry_repo is None:
            from repositories.business_mode import (
                EnterpriseInquiryRepository,
            )

            self._business_mode_enterprise_inquiry_repo = EnterpriseInquiryRepository(self.mongodb)
        return self._business_mode_enterprise_inquiry_repo

    @property
    def outbox_event_repo(self) -> "OutboxEventRepository":
        """Durable event staging for future service/event boundaries."""
        if self._outbox_event_repo is None:
            from repositories.common import OutboxEventRepository

            self._outbox_event_repo = OutboxEventRepository(self.mongodb)
        return self._outbox_event_repo

    # ── Services ──────────────────────────────────────────────────────

    @property
    def auth_service(self):
        if self._auth_service is None:
            from services.identity.auth_service import AuthService

            self._auth_service = AuthService(
                user_repo=self.user_repo,
                session_repo=self.session_repo,
                otp_repo=self.otp_repo,
                email_adapter=self.email_adapter,
                settings=self.settings,
                business_repo=self.business_repo,
            )
        return self._auth_service

    @property
    def registration_service(self):
        if self._registration_service is None:
            from services.identity.registration_service import RegistrationService

            self._registration_service = RegistrationService(
                business_repo=self.business_repo,
                user_repo=self.user_repo,
                project_service=self.project_service,
                auth_service=self.auth_service,
            )
        return self._registration_service

    @property
    def profile_service(self):
        if self._profile_service is None:
            from services.business_profile.profile_service import ProfileService

            self._profile_service = ProfileService(self.business_repo)
        return self._profile_service

    @property
    def status_service(self):
        if self._status_service is None:
            from services.business_profile.status_service import StatusService

            self._status_service = StatusService(self.business_repo)
        return self._status_service

    @property
    def tool_service(self):
        if self._tool_service is None:
            from services.tools.tool_service import ToolService

            self._tool_service = ToolService(
                self.business_repo,
                custom_tool_authoring_enabled=self.settings.is_custom_tool_authoring_enabled,
            )
        return self._tool_service

    @property
    def tool_request_service(self):
        if self._tool_request_service is None:
            from services.tools.tool_request_service import ToolRequestService

            self._tool_request_service = ToolRequestService(
                tool_request_repo=self.tool_request_repo,
                business_repo=self.business_repo,
            )
        return self._tool_request_service

    @property
    def document_service(self):
        if self._document_service is None:
            from services.documents.document_service import DocumentService

            self._document_service = DocumentService(
                document_repo=self.document_repo,
                settings=self.settings,
                storage_adapter=self.document_storage_adapter,
                context_engine_adapter=self.context_engine_adapter,
                resource_counter_service=self.business_mode_resource_counter_service,
            )
        return self._document_service

    @property
    def document_processing_trigger_service(self):
        if self._document_processing_trigger_service is None:
            from services.documents.processing_trigger import (
                DocumentProcessingTriggerService,
            )

            self._document_processing_trigger_service = DocumentProcessingTriggerService(
                self.file_processing_adapter,
                default_bucket=self.settings.s3_bucket_name,
            )
        return self._document_processing_trigger_service

    @property
    def project_service(self):
        if self._project_service is None:
            from services.documents.project_service import ProjectService

            self._project_service = ProjectService(
                project_repo=self.project_repo,
                document_repo=self.document_repo,
                document_service=self.document_service,
            )
        return self._project_service

    @property
    def custom_tool_service(self):
        if self._custom_tool_service is None:
            from services.tools.custom_tool_service import CustomToolService

            self._custom_tool_service = CustomToolService(
                repo=self.custom_tool_repo,
                draft_repo=self.custom_tool_draft_repo,
                settings=self.settings,
                mcp_server_url=self.settings.mcp_server_url,
                mcp_server_adapter=self.mcp_server_adapter,
                resource_counter_service=self.business_mode_resource_counter_service,
                outbox_service=self.outbox_service,
            )
        return self._custom_tool_service

    @property
    def knowledge_base_service(self):
        if self._knowledge_base_service is None:
            from services.knowledge_base.knowledge_base_service import KnowledgeBaseService

            self._knowledge_base_service = KnowledgeBaseService(
                repo=self.knowledge_base_repo,
                settings=self.settings,
                max_entries=getattr(self.settings, "max_kb_entries_per_business", 50),
                context_engine_adapter=self.context_engine_adapter,
                resource_counter_service=self.business_mode_resource_counter_service,
            )
        return self._knowledge_base_service

    @property
    def turn_signal_service(self):
        if self._turn_signal_service is None:
            from services.sessions.turn_signal_service import TurnSignalService

            self._turn_signal_service = TurnSignalService(
                repo=self.turn_signal_repo,
                kb_repo=self.knowledge_base_repo,
            )
        return self._turn_signal_service

    @property
    def tool_catalog_service(self):
        if self._tool_catalog_service is None:
            from services.tools.tool_catalog_service import ToolCatalogService

            self._tool_catalog_service = ToolCatalogService(
                self.tool_catalog_repo,
            )
        return self._tool_catalog_service

    @property
    def chat_session_service(self):
        if self._chat_session_service is None:
            from services.sessions.chat_session_service import ChatSessionService

            self._chat_session_service = ChatSessionService(
                repo=self.chat_session_repo, document_repo=self.document_repo
            )
        return self._chat_session_service

    @property
    def query_proxy_service(self) -> "QueryProxyService":
        """Ask AI proxy orchestration service used by the thin `/v1/query` routes."""
        if self._query_proxy_service is None:
            from services.query.dependencies import QueryProxyDependencies
            from services.query.query_proxy_service import QueryProxyService

            self._query_proxy_service = QueryProxyService(
                settings=self.settings,
                dependencies=QueryProxyDependencies.from_container(self),
            )
        return self._query_proxy_service

    @property
    def platform_admin_business_service(self) -> "PlatformAdminBusinessService":
        """Internal operator use cases for `/v1/admin/businesses*` routes."""
        if self._platform_admin_business_service is None:
            from services.platform_admin.platform_admin_service import PlatformAdminBusinessService

            self._platform_admin_business_service = PlatformAdminBusinessService(
                profile_service=self.profile_service,
                status_service=self.status_service,
                tool_service=self.tool_service,
                user_repo=self.user_repo,
            )
        return self._platform_admin_business_service

    @property
    def platform_admin_user_service(self) -> "PlatformAdminUserService":
        """Internal operator use cases for `/v1/admin/users*` routes."""
        if self._platform_admin_user_service is None:
            from services.platform_admin.platform_admin_service import PlatformAdminUserService

            self._platform_admin_user_service = PlatformAdminUserService(self.user_repo)
        return self._platform_admin_user_service

    # ── Business Mode services ────────────────────────────────────────

    @property
    def business_mode_plan_service(self) -> "PlanService":
        if self._business_mode_plan_service is None:
            from services.business_mode.plan_service import PlanService

            self._business_mode_plan_service = PlanService(self.business_mode_plan_config_repo)
        return self._business_mode_plan_service

    @property
    def business_mode_usage_service(self) -> "UsageService":
        if self._business_mode_usage_service is None:
            from services.business_mode.usage_service import UsageService

            self._business_mode_usage_service = UsageService(
                self.business_mode_usage_event_repo,
                self.business_mode_usage_summary_repo,
                self.business_mode_plan_service,
            )
        return self._business_mode_usage_service

    @property
    def business_mode_rate_limit_service(self) -> "RateLimitService":
        if self._business_mode_rate_limit_service is None:
            from services.business_mode.rate_limit_service import RateLimitService

            self._business_mode_rate_limit_service = RateLimitService(
                repo=self.business_mode_rate_limit_repo,
                plan_service=self.business_mode_plan_service,
            )
        return self._business_mode_rate_limit_service

    @property
    def business_mode_resource_counter_service(
        self,
    ) -> "BusinessModeResourceCounterService":
        if self._business_mode_resource_counter_service is None:
            from services.business_mode.resource_counter_service import (
                BusinessModeResourceCounterService,
            )

            self._business_mode_resource_counter_service = BusinessModeResourceCounterService(
                self.business_mode_resource_count_repo
            )
        return self._business_mode_resource_counter_service

    @property
    def business_mode_capacity_enforcement_service(
        self,
    ) -> "CapacityEnforcementService":
        if self._business_mode_capacity_enforcement_service is None:
            from services.business_mode.capacity_service import CapacityEnforcementService
            from services.knowledge_base.capacity import KnowledgeBaseCapacityHandler
            from services.tools.capacity import CustomToolCapacityHandler
            from services.verticals.dispatch.capacity import (
                build_vertical_capacity_handlers,
            )

            self._business_mode_capacity_enforcement_service = CapacityEnforcementService(
                handlers=[
                    *build_vertical_capacity_handlers(self),
                    KnowledgeBaseCapacityHandler(
                        self.knowledge_base_repo,
                        self.business_mode_resource_counter_service,
                    ),
                    CustomToolCapacityHandler(
                        self.custom_tool_repo,
                        self.business_mode_resource_counter_service,
                    ),
                ]
            )
        return self._business_mode_capacity_enforcement_service

    @property
    def business_mode_entitlement_service(self) -> "EntitlementService":
        if self._business_mode_entitlement_service is None:
            from services.business_mode.entitlement_service import EntitlementService

            self._business_mode_entitlement_service = EntitlementService(
                plan_service=self.business_mode_plan_service,
                usage_service=self.business_mode_usage_service,
                resource_count_repo=self.business_mode_resource_count_repo,
                capacity_enforcement_service=self.business_mode_capacity_enforcement_service,
                subscription_repo=self.business_mode_subscription_repo,
                grant_repo=self.business_mode_access_grant_repo,
                business_repo=self.business_repo,
                context_engine_adapter=self.context_engine_adapter,
                mcp_server_adapter=self.mcp_server_adapter,
            )
        return self._business_mode_entitlement_service

    @property
    def business_mode_subscription_service(self) -> "SubscriptionService":
        if self._business_mode_subscription_service is None:
            from services.business_mode.subscription_service import SubscriptionService

            self._business_mode_subscription_service = SubscriptionService(
                subscription_repo=self.business_mode_subscription_repo,
                grant_repo=self.business_mode_access_grant_repo,
                resource_count_repo=self.business_mode_resource_count_repo,
                capacity_enforcement_service=self.business_mode_capacity_enforcement_service,
                plan_service=self.business_mode_plan_service,
                context_engine_adapter=self.context_engine_adapter,
                mcp_server_adapter=self.mcp_server_adapter,
            )
        return self._business_mode_subscription_service

    @property
    def business_mode_payment_service(self) -> "PaymentService":
        if self._business_mode_payment_service is None:
            from services.business_mode.payment_service import PaymentService

            self._business_mode_payment_service = PaymentService(
                plan_service=self.business_mode_plan_service,
                subscription_service=self.business_mode_subscription_service,
                checkout_repo=self.business_mode_checkout_intent_repo,
                payment_repo=self.business_mode_payment_record_repo,
                billing_profile_repo=self.business_mode_billing_profile_repo,
                enterprise_inquiry_repo=self.business_mode_enterprise_inquiry_repo,
                invoice_repo=self.business_mode_invoice_record_repo,
                webhook_repo=self.business_mode_webhook_event_repo,
                plan_change_request_repo=self.business_mode_plan_change_request_repo,
                provider_adapter=self.razorpay_adapter,
                settings=self.settings,
            )
        return self._business_mode_payment_service

    @property
    def outbox_service(self) -> "OutboxService":
        """Application facade for staging events before future relay publish."""
        if self._outbox_service is None:
            from services.common.outbox_service import OutboxService

            self._outbox_service = OutboxService(self.outbox_event_repo)
        return self._outbox_service


@lru_cache
def get_container() -> Container:
    """Get singleton container. Survives Lambda warm starts."""
    return Container(get_settings())
