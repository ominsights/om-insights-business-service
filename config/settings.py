"""
Application settings using Pydantic Settings.

Loads configuration from environment variables with sensible defaults.
"""

import json
import os
from functools import lru_cache
from typing import Dict, Optional

import boto3
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    # Environment
    environment: str = "dev"
    log_level: str = "INFO"
    debug: bool = False
    service_name: str = "business-service"

    # MongoDB Configuration
    mongodb_uri: Optional[str] = None
    mongodb_secret_name: Optional[str] = None
    mongodb_database: str = "business-service"  # Business service owns this database
    mongodb_auto_create_indexes: Optional[bool] = None

    # Collection Names - Business Domain
    businesses_collection: str = "businesses"

    # Collection Names - User/Auth Domain
    users_collection: str = "users"
    sessions_collection: str = "sessions"
    otp_codes_collection: str = "otp_codes"
    turn_signals_collection: str = "turn_signals"
    turn_signals_ttl_days: int = 90

    # OTP Configuration (email OTP for auth)
    otp_length: int = 6
    otp_expiry_minutes: int = 10
    otp_max_attempts: int = 3

    # JWT / OIDC Configuration
    jwt_secret_key: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("JWT_SECRET_KEY", "JWT_SECRET"),
    )
    jwt_secret_name: Optional[str] = None
    jwt_private_key: Optional[str] = None
    jwt_public_key: Optional[str] = None
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "http://localhost:8005"
    jwt_audience: str = "ominsights-clients"
    jwt_key_id: str = "ominsights-default"
    access_token_expire_minutes: int = 1440  # 24 hours
    refresh_token_expire_days: int = 7

    # Email Configuration (SMTP)
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    from_email: str = "noreply@ominsights.in"
    from_name: str = "OmInsights"

    # Business Configuration
    default_domain: str = "all"
    default_subdomain: str = "general"

    # AWS Configuration (for Lambda)
    aws_region: str = "ap-south-1"
    document_processing_input_queue_url: Optional[str] = None
    legal_order_pdf_download_queue_url: Optional[str] = None

    # OpenAI Configuration (for AI enrichment)
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o-mini"

    # Frontend / public ingress configuration
    frontend_url: Optional[str] = None

    # Razorpay / billing configuration.
    # Live-money switch after KYC is configuration-only: set live key id,
    # live key/webhook secrets through Secrets Manager or env, and
    # RAZORPAY_TEST_MODE=false. Do not reintroduce fake runtime adapters.
    razorpay_key_id: Optional[str] = None
    razorpay_key_secret: Optional[str] = None
    razorpay_key_secret_name: Optional[str] = None
    razorpay_webhook_secret: Optional[str] = None
    razorpay_webhook_secret_name: Optional[str] = None
    razorpay_test_mode: bool = True
    payment_checkout_idempotency_minutes: int = 30
    payment_order_expiry_minutes: int = 30
    annual_subscription_grace_days: int = 14
    annual_renewal_reminder_offsets_days: str = "30,14,7,1"
    ominsights_gst_state_code: str = "29"

    # Enrichment Configuration
    enrichment_timeout_seconds: int = 300
    max_pages_to_crawl: int = 5
    max_file_size_mb: int = 10
    max_files_per_business: int = 5
    custom_tool_limit_free: int = 3
    custom_tool_limit_pro: int = 5
    custom_tool_limit_enterprise: Optional[int] = None
    custom_tool_authoring_enabled: Optional[bool] = None

    # File Storage
    # Storage: "s3" (default for prod/dev) or "local" (only for ENVIRONMENT=local).
    # Override via FILE_STORAGE_TYPE env var.
    file_storage_type: str = "s3"
    s3_bucket_name: str = "ominsights-documents"
    local_upload_dir: str = "./uploads/documents"

    # Context Engine (for cache invalidation on document changes)
    context_engine_url: str = "http://localhost:8000"
    context_engine_api_key: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("CONTEXT_ENGINE_API_KEY", "CE_API_KEY"),
    )
    context_engine_api_key_secret_name: Optional[str] = None
    internal_service_api_key: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("INTERNAL_SERVICE_API_KEY", "BS_INTERNAL_API_KEY"),
    )
    internal_service_api_key_secret_name: Optional[str] = None
    # Browser AI queries go through the Business Service proxy. Deployment stacks
    # may override this to stay below the active API Gateway/ALB edge deadline.
    context_engine_query_timeout_seconds: float = 55.0
    context_engine_query_edge_timeout_seconds: float = 30.0
    context_engine_query_timeout_safety_margin_seconds: float = 5.0
    context_engine_session_summary_timeout_seconds: float = 10.0

    # MCP Server (for cache invalidation on tool changes)
    mcp_server_url: str = "http://localhost:8001"

    # Legal vertical providers
    legal_ecourts_india_base_url: str = "https://webapi.ecourtsindia.com"
    legal_ecourts_india_api_token: Optional[str] = None
    legal_ecourts_india_api_token_secret_name: Optional[str] = None
    legal_ecourts_india_auth_mode: str = "bearer"
    legal_ecourts_india_api_key_query_param: str = "api_key"
    legal_ecourts_india_timeout_seconds: float = 15.0
    legal_indian_kanoon_base_url: str = "https://api.indiankanoon.org"
    legal_indian_kanoon_api_token: Optional[str] = None
    legal_indian_kanoon_api_token_secret_name: Optional[str] = None
    legal_indian_kanoon_timeout_seconds: float = 15.0
    legal_provider_proof_enabled: Optional[bool] = None

    @property
    def is_production(self) -> bool:
        """Check if running in production environment."""
        return self.environment.lower() in {"prod", "production"}

    @property
    def is_strict_environment(self) -> bool:
        """Check if this profile must fail fast on missing credentials."""
        return self.environment.lower() in {"stage", "staging", "prod", "production"}

    @property
    def is_local_development(self) -> bool:
        """Check if local-dev conveniences such as wildcard CORS are allowed."""
        return self.environment.lower() in {"local", "dev", "development", "test", "testing"}

    @property
    def is_custom_tool_authoring_enabled(self) -> bool:
        """
        Whether users may create or mutate custom tools.

        Staging/prod default to disabled for P0A beta to avoid writing user-created
        tool data into the direct BS -> mcp-server.tools path before the MCP
        control-plane contract exists. Local/dev stays enabled unless overridden.
        """
        if self.custom_tool_authoring_enabled is not None:
            return self.custom_tool_authoring_enabled
        return self.environment.lower() in {"local", "dev", "development"}

    @property
    def should_auto_create_mongodb_indexes(self) -> bool:
        """
        Whether application requests may create or verify MongoDB indexes.

        Deploys and local QA should create indexes via the release/setup script
        so Lambda cold starts and first user requests do not pay index-management
        round trips against Atlas. Set MONGODB_AUTO_CREATE_INDEXES=true only for
        throwaway local databases where request-time index creation is acceptable.
        """
        if self.mongodb_auto_create_indexes is not None:
            return self.mongodb_auto_create_indexes
        return False

    @property
    def context_engine_auth_headers(self) -> Dict[str, str]:
        """Headers for Business Service -> Context Engine calls."""
        if not self.context_engine_api_key:
            return {}
        return {"X-API-Key": self.context_engine_api_key}

    @property
    def effective_context_engine_query_timeout_seconds(self) -> float:
        """
        Runtime timeout budget for synchronous browser-visible CE queries.

        Stage/prod currently sit behind API Gateway HTTP API, whose Lambda
        integration cannot outwait the public edge deadline. Clamp the outbound
        CE wait below that deadline so users get a typed CE_TIMEOUT response
        from Business Service instead of an opaque Gateway timeout.
        """
        configured = max(float(self.context_engine_query_timeout_seconds or 0), 1.0)
        if not self.is_strict_environment:
            return configured
        edge_budget = max(
            float(self.context_engine_query_edge_timeout_seconds or 30.0)
            - float(self.context_engine_query_timeout_safety_margin_seconds or 0.0),
            1.0,
        )
        return min(configured, edge_budget)

    @property
    def is_legal_provider_proof_enabled(self) -> bool:
        """Whether legal provider proof endpoints may call external APIs."""
        if self.legal_provider_proof_enabled is not None:
            return self.legal_provider_proof_enabled
        return self.environment.lower() in {"local", "dev", "development"}

    def custom_tool_limit_for_plan(self, plan: Optional[str]) -> Optional[int]:
        """Return the configured custom-tool limit for a business plan."""
        normalized = (plan or "").strip().lower()
        if normalized in {"enterprise"}:
            return self.custom_tool_limit_enterprise
        if normalized in {"professional", "pro"}:
            return self.custom_tool_limit_pro
        return self.custom_tool_limit_free


@lru_cache
def get_settings() -> Settings:
    """
    Get cached settings instance.

    Uses lru_cache to ensure settings are only loaded once.
    """
    settings = Settings()
    if settings.is_local_development and settings.file_storage_type == "s3" and not os.getenv("FILE_STORAGE_TYPE"):
        settings.file_storage_type = "local"
    settings.mongodb_uri = settings.mongodb_uri or _resolve_secret_env_value(settings.mongodb_secret_name)
    settings.jwt_secret_key = settings.jwt_secret_key or _resolve_secret_env_value(settings.jwt_secret_name)
    settings.context_engine_api_key = (
        settings.context_engine_api_key
        or _resolve_secret_env_value(settings.context_engine_api_key_secret_name)
        or os.getenv("CE_API_KEY")
    )
    settings.internal_service_api_key = (
        settings.internal_service_api_key
        or _resolve_secret_env_value(settings.internal_service_api_key_secret_name)
        or os.getenv("INTERNAL_SERVICE_API_KEY")
    )
    settings.legal_ecourts_india_api_token = settings.legal_ecourts_india_api_token or _resolve_secret_env_value(
        settings.legal_ecourts_india_api_token_secret_name
    )
    settings.legal_indian_kanoon_api_token = settings.legal_indian_kanoon_api_token or _resolve_secret_env_value(
        settings.legal_indian_kanoon_api_token_secret_name
    )
    settings.razorpay_key_secret = settings.razorpay_key_secret or _resolve_secret_env_value(
        settings.razorpay_key_secret_name
    )
    settings.razorpay_webhook_secret = settings.razorpay_webhook_secret or _resolve_secret_env_value(
        settings.razorpay_webhook_secret_name
    )
    _validate_runtime_settings(settings)
    return settings


def _validate_runtime_settings(settings: Settings) -> None:
    """Fail startup on missing strict-environment credentials without logging values."""
    if not settings.is_strict_environment:
        return

    missing: list[str] = []

    if not settings.mongodb_uri:
        missing.append("MONGODB_URI or MONGODB_SECRET_NAME")

    jwt_algorithm = (settings.jwt_algorithm or "").upper()
    if jwt_algorithm.startswith("HS") and not settings.jwt_secret_key:
        missing.append("JWT_SECRET_KEY or JWT_SECRET_NAME")
    if jwt_algorithm.startswith("RS"):
        if not settings.jwt_private_key:
            missing.append("JWT_PRIVATE_KEY")
        if not settings.jwt_public_key:
            missing.append("JWT_PUBLIC_KEY")

    if not settings.frontend_url:
        missing.append("FRONTEND_URL")
    if not settings.context_engine_url:
        missing.append("CONTEXT_ENGINE_URL")
    if not settings.context_engine_api_key:
        missing.append("CONTEXT_ENGINE_API_KEY or CONTEXT_ENGINE_API_KEY_SECRET_NAME")
    if not settings.internal_service_api_key:
        missing.append("INTERNAL_SERVICE_API_KEY or INTERNAL_SERVICE_API_KEY_SECRET_NAME")

    if settings.file_storage_type.lower() == "s3" and not settings.s3_bucket_name:
        missing.append("S3_BUCKET_NAME")

    if not settings.razorpay_test_mode:
        if not settings.razorpay_key_id:
            missing.append("RAZORPAY_KEY_ID")
        if not settings.razorpay_key_secret:
            missing.append("RAZORPAY_KEY_SECRET or RAZORPAY_KEY_SECRET_NAME")
        if not settings.razorpay_webhook_secret:
            missing.append("RAZORPAY_WEBHOOK_SECRET or RAZORPAY_WEBHOOK_SECRET_NAME")

    if settings.is_legal_provider_proof_enabled and not settings.legal_ecourts_india_api_token:
        missing.append("LEGAL_ECOURTS_INDIA_API_TOKEN or LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME")

    if missing:
        keys = ", ".join(dict.fromkeys(missing))
        raise ValueError(f"Missing required strict-environment settings: {keys}")


@lru_cache
def _resolve_secret_env_value(secret_name: Optional[str]) -> Optional[str]:
    if not secret_name:
        return None
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-south-1"
    client = boto3.client("secretsmanager", region_name=region)
    payload = client.get_secret_value(SecretId=secret_name).get("SecretString", "")
    if not payload:
        return None
    try:
        data = json.loads(payload)
        if isinstance(data, dict):
            return data.get("value") or data.get("secret") or payload
    except json.JSONDecodeError:
        pass
    return payload
