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
    from repositories.billing_entitlements import (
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
    from repositories.learning_observations import LearningObservationRepository
    from services.ask_ai.ask_ai_proxy_service import AskAiProxyService
    from services.billing_entitlements.capacity_service import CapacityEnforcementService
    from services.billing_entitlements.entitlement_service import EntitlementService
    from services.billing_entitlements.payment_service import PaymentService
    from services.billing_entitlements.plan_service import PlanService
    from services.billing_entitlements.rate_limit_service import RateLimitService
    from services.billing_entitlements.resource_counter_service import (
        BillingResourceCounterService,
    )
    from services.billing_entitlements.subscription_service import SubscriptionService
    from services.billing_entitlements.usage_service import UsageService
    from services.common.outbox_service import OutboxService
    from services.learning_observations import LearningObservationService
    from services.platform_admin.platform_admin_service import (
        PlatformAdminBusinessService,
        PlatformAdminUserService,
    )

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

        # Owner-local containers. Root remains the app composer; bounded areas
        # own their internal repo/service wiring for future extraction.
        self._identity_container = None
        self._business_profile_container = None
        self._documents_container = None
        self._tools_container = None
        self._knowledge_base_container = None
        self._learning_observation_container = None
        self._chat_sessions_container = None
        self._billing_entitlements_container = None
        self._common_container = None
        self._platform_admin_container = None
        self._ask_ai_proxy_service = None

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

    # ── Owner-local containers ───────────────────────────────────────

    @property
    def identity(self):
        """Identity composition root: users, auth, sessions, and OTP."""
        if self._identity_container is None:
            from services.identity.container import IdentityContainer

            self._identity_container = IdentityContainer(self)
        return self._identity_container

    @property
    def business_profile(self):
        """Business profile composition root: tenant workspace identity."""
        if self._business_profile_container is None:
            from services.business_profile.container import BusinessProfileContainer

            self._business_profile_container = BusinessProfileContainer(self)
        return self._business_profile_container

    @property
    def documents(self):
        """Document/project composition root."""
        if self._documents_container is None:
            from services.documents.container import DocumentsContainer

            self._documents_container = DocumentsContainer(self)
        return self._documents_container

    @property
    def tools(self):
        """Tool control-plane composition root."""
        if self._tools_container is None:
            from services.tools.container import ToolsContainer

            self._tools_container = ToolsContainer(self)
        return self._tools_container

    @property
    def knowledge_base(self):
        """Knowledge Base composition root."""
        if self._knowledge_base_container is None:
            from services.knowledge_base.container import KnowledgeBaseContainer

            self._knowledge_base_container = KnowledgeBaseContainer(self)
        return self._knowledge_base_container

    @property
    def learning_observations(self):
        """Observe-only learning-candidate composition root."""
        if self._learning_observation_container is None:
            from services.learning_observations.container import LearningObservationContainer

            self._learning_observation_container = LearningObservationContainer(self)
        return self._learning_observation_container

    @property
    def chat_sessions(self):
        """Ask AI sessions composition root."""
        if self._chat_sessions_container is None:
            from services.chat_sessions.container import ChatSessionsContainer

            self._chat_sessions_container = ChatSessionsContainer(self)
        return self._chat_sessions_container

    @property
    def billing_entitlements(self):
        """Billing, entitlement, usage, resource-count, and payment composition root."""
        if self._billing_entitlements_container is None:
            from services.billing_entitlements.container import BillingEntitlementsContainer

            self._billing_entitlements_container = BillingEntitlementsContainer(self)
        return self._billing_entitlements_container

    @property
    def common(self):
        """Shared application services that span future boundaries."""
        if self._common_container is None:
            from services.common.container import CommonContainer

            self._common_container = CommonContainer(self)
        return self._common_container

    @property
    def platform_admin(self):
        """Internal operator workflow composition root."""
        if self._platform_admin_container is None:
            from services.platform_admin.container import PlatformAdminContainer

            self._platform_admin_container = PlatformAdminContainer(self)
        return self._platform_admin_container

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
        """Payment provider adapter for Billing Entitlements checkout/webhooks."""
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
        return self.business_profile.business_repo

    @property
    def user_repo(self):
        return self.identity.user_repo

    @property
    def session_repo(self):
        return self.identity.session_repo

    @property
    def otp_repo(self):
        return self.identity.otp_repo

    @property
    def tool_request_repo(self):
        return self.tools.tool_request_repo

    @property
    def tool_catalog_repo(self):
        return self.tools.tool_catalog_repo

    @property
    def knowledge_base_repo(self):
        return self.knowledge_base.knowledge_base_repo

    @property
    def learning_observation_repo(self) -> "LearningObservationRepository":
        return self.learning_observations.learning_observation_repo

    @property
    def custom_tool_repo(self):
        return self.tools.custom_tool_repo

    @property
    def custom_tool_draft_repo(self):
        return self.tools.custom_tool_draft_repo

    @property
    def chat_session_repo(self):
        return self.chat_sessions.chat_session_repo

    @property
    def document_repo(self):
        return self.documents.document_repo

    @property
    def project_repo(self):
        return self.documents.project_repo

    # ── Billing Entitlements repositories ────────────────────────────────────

    @property
    def billing_entitlements_plan_config_repo(self) -> "PlanConfigRepository":
        return self.billing_entitlements.plan_config_repo

    @property
    def billing_entitlements_subscription_repo(self) -> "SubscriptionRepository":
        return self.billing_entitlements.subscription_repo

    @property
    def billing_entitlements_access_grant_repo(self) -> "AccessGrantRepository":
        return self.billing_entitlements.access_grant_repo

    @property
    def billing_entitlements_usage_event_repo(self) -> "UsageEventRepository":
        return self.billing_entitlements.usage_event_repo

    @property
    def billing_entitlements_usage_summary_repo(self) -> "UsageSummaryRepository":
        return self.billing_entitlements.usage_summary_repo

    @property
    def billing_entitlements_resource_count_repo(self) -> "ResourceCountRepository":
        return self.billing_entitlements.resource_count_repo

    @property
    def billing_entitlements_rate_limit_repo(self) -> "RateLimitRepository":
        return self.billing_entitlements.rate_limit_repo

    @property
    def billing_entitlements_checkout_intent_repo(self) -> "CheckoutIntentRepository":
        return self.billing_entitlements.checkout_intent_repo

    @property
    def billing_entitlements_payment_record_repo(self) -> "PaymentRecordRepository":
        return self.billing_entitlements.payment_record_repo

    @property
    def billing_entitlements_billing_profile_repo(self) -> "BillingProfileRepository":
        return self.billing_entitlements.billing_profile_repo

    @property
    def billing_entitlements_invoice_record_repo(self) -> "InvoiceRecordRepository":
        return self.billing_entitlements.invoice_record_repo

    @property
    def billing_entitlements_webhook_event_repo(self) -> "WebhookEventRepository":
        return self.billing_entitlements.webhook_event_repo

    @property
    def billing_entitlements_plan_change_request_repo(self) -> "PlanChangeRequestRepository":
        return self.billing_entitlements.plan_change_request_repo

    @property
    def billing_entitlements_enterprise_inquiry_repo(self) -> "EnterpriseInquiryRepository":
        return self.billing_entitlements.enterprise_inquiry_repo

    @property
    def outbox_event_repo(self) -> "OutboxEventRepository":
        """Durable event staging for future service/event boundaries."""
        return self.common.outbox_event_repo

    # ── Services ──────────────────────────────────────────────────────

    @property
    def auth_service(self):
        return self.identity.auth_service

    @property
    def registration_service(self):
        return self.identity.registration_service

    @property
    def profile_service(self):
        return self.business_profile.profile_service

    @property
    def status_service(self):
        return self.business_profile.status_service

    @property
    def tool_config_service(self):
        return self.tools.tool_config_service

    @property
    def tool_request_service(self):
        return self.tools.tool_request_service

    @property
    def document_service(self):
        return self.documents.document_service

    @property
    def document_processing_trigger_service(self):
        return self.documents.document_processing_trigger_service

    @property
    def project_service(self):
        return self.documents.project_service

    @property
    def document_scope_validation_service(self):
        return self.documents.scope_validation_service

    @property
    def custom_tool_service(self):
        return self.tools.custom_tool_service

    @property
    def knowledge_base_service(self):
        return self.knowledge_base.knowledge_base_service

    @property
    def learning_observation_service(self) -> "LearningObservationService":
        return self.learning_observations.learning_observation_service

    @property
    def tool_catalog_service(self):
        return self.tools.tool_catalog_service

    @property
    def chat_session_service(self):
        return self.chat_sessions.chat_session_service

    @property
    def ask_ai_proxy_service(self) -> "AskAiProxyService":
        """Ask AI proxy orchestration service used by the thin `/v1/query` routes."""
        if self._ask_ai_proxy_service is None:
            from services.ask_ai.ask_ai_proxy_service import AskAiProxyService
            from services.ask_ai.dependencies import AskAiDependencies

            self._ask_ai_proxy_service = AskAiProxyService(
                settings=self.settings,
                dependencies=AskAiDependencies.from_container(self),
            )
        return self._ask_ai_proxy_service

    @property
    def platform_admin_business_service(self) -> "PlatformAdminBusinessService":
        """Internal operator use cases for `/v1/admin/businesses*` routes."""
        return self.platform_admin.business_service

    @property
    def platform_admin_user_service(self) -> "PlatformAdminUserService":
        """Internal operator use cases for `/v1/admin/users*` routes."""
        return self.platform_admin.user_service

    # ── Billing Entitlements services ────────────────────────────────────────

    @property
    def billing_entitlements_plan_service(self) -> "PlanService":
        return self.billing_entitlements.plan_service

    @property
    def billing_entitlements_usage_service(self) -> "UsageService":
        return self.billing_entitlements.usage_service

    @property
    def billing_entitlements_rate_limit_service(self) -> "RateLimitService":
        return self.billing_entitlements.rate_limit_service

    @property
    def billing_entitlements_resource_counter_service(
        self,
    ) -> "BillingResourceCounterService":
        return self.billing_entitlements.resource_counter_service

    @property
    def billing_entitlements_capacity_enforcement_service(
        self,
    ) -> "CapacityEnforcementService":
        return self.billing_entitlements.capacity_enforcement_service

    @property
    def billing_entitlements_entitlement_service(self) -> "EntitlementService":
        return self.billing_entitlements.entitlement_service

    @property
    def billing_entitlements_subscription_service(self) -> "SubscriptionService":
        return self.billing_entitlements.subscription_service

    @property
    def billing_entitlements_payment_service(self) -> "PaymentService":
        return self.billing_entitlements.payment_service

    @property
    def outbox_service(self) -> "OutboxService":
        """Application facade for staging events before future relay publish."""
        return self.common.outbox_service


@lru_cache
def get_container() -> Container:
    """Get singleton container. Survives Lambda warm starts."""
    return Container(get_settings())
