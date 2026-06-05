"""Legal vertical runtime configuration.

Core `config.settings.Settings` intentionally stays platform-owned. India Legal
provider URLs, tokens, queue URLs, and worker timeouts live here so adding a new
vertical means adding a new vertical-local config module, not editing core.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from config.secrets import resolve_secret_env_value as _resolve_secret_env_value


class LegalVerticalSettings(BaseSettings):
    """Settings owned by the Legal vertical and its provider integrations."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
        validate_by_name=True,
    )

    # Shared runtime values consumed by Legal-owned workers/services.
    environment: str = Field(
        default="dev",
        validation_alias=AliasChoices("environment", "ENVIRONMENT"),
    )
    aws_region: str = Field(
        default="ap-south-1",
        validation_alias=AliasChoices("aws_region", "AWS_REGION", "AWS_DEFAULT_REGION"),
    )
    max_file_size_mb: int = Field(
        default=10,
        validation_alias=AliasChoices("max_file_size_mb", "MAX_FILE_SIZE_MB"),
    )

    # Legal provider and worker configuration.
    provider_sync_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("provider_sync_enabled", "LEGAL_PROVIDER_SYNC_ENABLED"),
    )
    ecourts_india_base_url: str = Field(
        default="https://webapi.ecourtsindia.com",
        validation_alias=AliasChoices("ecourts_india_base_url", "LEGAL_ECOURTS_INDIA_BASE_URL"),
    )
    ecourts_india_api_token: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("ecourts_india_api_token", "LEGAL_ECOURTS_INDIA_API_TOKEN"),
    )
    ecourts_india_api_token_secret_name: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices(
            "ecourts_india_api_token_secret_name",
            "LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME",
        ),
    )
    ecourts_india_auth_mode: str = Field(
        default="bearer",
        validation_alias=AliasChoices("ecourts_india_auth_mode", "LEGAL_ECOURTS_INDIA_AUTH_MODE"),
    )
    ecourts_india_api_key_query_param: str = Field(
        default="api_key",
        validation_alias=AliasChoices(
            "ecourts_india_api_key_query_param",
            "LEGAL_ECOURTS_INDIA_API_KEY_QUERY_PARAM",
        ),
    )
    ecourts_india_timeout_seconds: float = Field(
        default=15.0,
        validation_alias=AliasChoices("ecourts_india_timeout_seconds", "LEGAL_ECOURTS_INDIA_TIMEOUT_SECONDS"),
    )
    order_pdf_download_queue_url: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("order_pdf_download_queue_url", "LEGAL_ORDER_PDF_DOWNLOAD_QUEUE_URL"),
    )
    matter_ai_summary_queue_url: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("matter_ai_summary_queue_url", "LEGAL_MATTER_AI_SUMMARY_QUEUE_URL"),
    )
    obligation_review_queue_url: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("obligation_review_queue_url", "LEGAL_OBLIGATION_REVIEW_QUEUE_URL"),
    )
    matter_ai_summary_local_worker_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "matter_ai_summary_local_worker_enabled",
            "LEGAL_MATTER_AI_SUMMARY_LOCAL_WORKER_ENABLED",
        ),
    )
    obligation_review_local_worker_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "obligation_review_local_worker_enabled",
            "LEGAL_OBLIGATION_REVIEW_LOCAL_WORKER_ENABLED",
        ),
    )
    matter_ai_summary_ce_timeout_seconds: int = Field(
        default=120,
        validation_alias=AliasChoices(
            "matter_ai_summary_ce_timeout_seconds",
            "LEGAL_MATTER_AI_SUMMARY_CE_TIMEOUT_SECONDS",
        ),
    )
    obligation_review_ce_timeout_seconds: int = Field(
        default=90,
        validation_alias=AliasChoices(
            "obligation_review_ce_timeout_seconds",
            "LEGAL_OBLIGATION_REVIEW_CE_TIMEOUT_SECONDS",
        ),
    )
    matter_ai_summary_ce_schema_retry_attempts: int = Field(
        default=1,
        validation_alias=AliasChoices(
            "matter_ai_summary_ce_schema_retry_attempts",
            "LEGAL_MATTER_AI_SUMMARY_CE_SCHEMA_RETRY_ATTEMPTS",
        ),
    )
    matter_ai_summary_schema_repair_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "matter_ai_summary_schema_repair_enabled",
            "LEGAL_MATTER_AI_SUMMARY_SCHEMA_REPAIR_ENABLED",
        ),
    )
    matter_ai_summary_schema_repair_max_attempts: int = Field(
        default=1,
        validation_alias=AliasChoices(
            "matter_ai_summary_schema_repair_max_attempts",
            "LEGAL_MATTER_AI_SUMMARY_SCHEMA_REPAIR_MAX_ATTEMPTS",
        ),
    )
    # Legal briefs are user-triggered after import/refresh, so the default cap
    # should protect CE from pathological payloads without starving normal
    # Indian matter context such as IAs, orders, notices, and source deltas.
    matter_ai_summary_intelligence_packet_max_chars: int = Field(
        default=32000,
        validation_alias=AliasChoices(
            "matter_ai_summary_intelligence_packet_max_chars",
            "LEGAL_MATTER_AI_SUMMARY_INTELLIGENCE_PACKET_MAX_CHARS",
        ),
    )
    matter_ai_summary_source_packet_max_chars: int = Field(
        default=50000,
        validation_alias=AliasChoices(
            "matter_ai_summary_source_packet_max_chars",
            "LEGAL_MATTER_AI_SUMMARY_SOURCE_PACKET_MAX_CHARS",
        ),
    )
    obligation_review_source_packet_max_chars: int = Field(
        default=50000,
        validation_alias=AliasChoices(
            "obligation_review_source_packet_max_chars",
            "LEGAL_OBLIGATION_REVIEW_SOURCE_PACKET_MAX_CHARS",
        ),
    )
    legal_intelligence_kill_all: bool = Field(
        default=False,
        validation_alias=AliasChoices("legal_intelligence_kill_all", "LEGAL_INTELLIGENCE_KILL_ALL"),
    )
    legal_intelligence_pre_classification_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "legal_intelligence_pre_classification_enabled",
            "LEGAL_INTELLIGENCE_PRE_CLASSIFICATION_ENABLED",
        ),
    )
    legal_intelligence_post_validation_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "legal_intelligence_post_validation_enabled",
            "LEGAL_INTELLIGENCE_POST_VALIDATION_ENABLED",
        ),
    )
    legal_intelligence_post_validation_mode: str = Field(
        default="observe",
        validation_alias=AliasChoices(
            "legal_intelligence_post_validation_mode",
            "LEGAL_INTELLIGENCE_POST_VALIDATION_MODE",
        ),
    )
    legal_intelligence_faithfulness_judge_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "legal_intelligence_faithfulness_judge_enabled",
            "LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_ENABLED",
        ),
    )
    legal_intelligence_faithfulness_judge_async: bool = Field(
        default=True,
        validation_alias=AliasChoices(
            "legal_intelligence_faithfulness_judge_async",
            "LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_ASYNC",
        ),
    )
    # The faithfulness judge is observe-only and async. Keep its CE/tool envelope
    # shorter than full brief generation so QA work cannot burn Lambda time when
    # the judge provider is slow.
    legal_intelligence_faithfulness_judge_timeout_seconds: int = Field(
        default=30,
        ge=1,
        validation_alias=AliasChoices(
            "legal_intelligence_faithfulness_judge_timeout_seconds",
            "LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_TIMEOUT_SECONDS",
        ),
    )
    legal_intelligence_rule_cache_ttl_seconds: int = Field(
        default=300,
        validation_alias=AliasChoices(
            "legal_intelligence_rule_cache_ttl_seconds",
            "LEGAL_INTELLIGENCE_RULE_CACHE_TTL_SECONDS",
        ),
    )
    order_pdf_conversion_timeout_seconds: int = Field(
        default=300,
        validation_alias=AliasChoices(
            "order_pdf_conversion_timeout_seconds",
            "LEGAL_ORDER_PDF_CONVERSION_TIMEOUT_SECONDS",
        ),
    )
    order_pdf_presigned_host_allowlist: str = Field(
        default="amazonaws.com",
        validation_alias=AliasChoices(
            "order_pdf_presigned_host_allowlist",
            "LEGAL_ORDER_PDF_PRESIGNED_HOST_ALLOWLIST",
        ),
    )

    @property
    def is_production(self) -> bool:
        """Whether Legal code is running with production runtime behavior."""
        return self.environment.lower() in {"prod", "production"}

    @property
    def is_strict_environment(self) -> bool:
        """Whether Legal provider credentials should fail fast on first use."""
        return self.environment.lower() in {"stage", "staging", "prod", "production"}

    @property
    def trusted_order_pdf_presigned_hosts(self) -> tuple[str, ...]:
        """Host suffixes allowed for provider-issued presigned order PDF URLs."""
        return tuple(
            host.strip().lower() for host in self.order_pdf_presigned_host_allowlist.split(",") if host.strip()
        )


def _validate_legal_vertical_settings(settings: LegalVerticalSettings) -> None:
    """Fail fast for Legal-only strict-environment provider requirements."""
    if not settings.is_strict_environment:
        return
    if settings.provider_sync_enabled and not settings.ecourts_india_api_token:
        raise ValueError(
            "Missing required Legal vertical settings: "
            "LEGAL_ECOURTS_INDIA_API_TOKEN or "
            "LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME"
        )


@lru_cache
def get_legal_settings() -> LegalVerticalSettings:
    """Return cached Legal settings with vertical-owned secret resolution."""
    settings = LegalVerticalSettings()
    settings.ecourts_india_api_token = settings.ecourts_india_api_token or _resolve_secret_env_value(
        settings.ecourts_india_api_token_secret_name
    )
    _validate_legal_vertical_settings(settings)
    return settings
