"""Legal vertical settings tests.

These contracts intentionally live with Legal tests because provider secrets
and worker config are vertical-owned, not platform settings.
"""

from pathlib import Path

import pytest

from services.verticals.legal import config as legal_config_module
from services.verticals.legal.config import LegalVerticalSettings


def _clear_legal_runtime_env(monkeypatch) -> None:
    for key in [
        "ENVIRONMENT",
        "AWS_REGION",
        "AWS_DEFAULT_REGION",
        "MAX_FILE_SIZE_MB",
        "LEGAL_PROVIDER_SYNC_ENABLED",
        "LEGAL_ECOURTS_INDIA_BASE_URL",
        "LEGAL_ECOURTS_INDIA_API_TOKEN",
        "LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME",
        "LEGAL_ECOURTS_INDIA_AUTH_MODE",
        "LEGAL_ECOURTS_INDIA_API_KEY_QUERY_PARAM",
        "LEGAL_ECOURTS_INDIA_TIMEOUT_SECONDS",
        "LEGAL_ORDER_PDF_DOWNLOAD_QUEUE_URL",
        "LEGAL_ORDER_PDF_CONVERSION_TIMEOUT_SECONDS",
        "LEGAL_MATTER_AI_SUMMARY_QUEUE_URL",
        "LEGAL_OBLIGATION_REVIEW_QUEUE_URL",
        "LEGAL_OBLIGATION_REVIEW_LOCAL_WORKER_ENABLED",
        "LEGAL_OBLIGATION_REVIEW_CE_TIMEOUT_SECONDS",
        "LEGAL_OBLIGATION_REVIEW_SOURCE_PACKET_MAX_CHARS",
        "LEGAL_MATTER_AI_SUMMARY_CE_TIMEOUT_SECONDS",
        "LEGAL_MATTER_AI_SUMMARY_CE_SCHEMA_RETRY_ATTEMPTS",
        "LEGAL_MATTER_AI_SUMMARY_SCHEMA_REPAIR_ENABLED",
        "LEGAL_MATTER_AI_SUMMARY_SCHEMA_REPAIR_MAX_ATTEMPTS",
        "LEGAL_MATTER_AI_SUMMARY_INTELLIGENCE_PACKET_MAX_CHARS",
        "LEGAL_MATTER_AI_SUMMARY_SOURCE_PACKET_MAX_CHARS",
        "LEGAL_INTELLIGENCE_KILL_ALL",
        "LEGAL_INTELLIGENCE_PRE_CLASSIFICATION_ENABLED",
        "LEGAL_INTELLIGENCE_POST_VALIDATION_ENABLED",
        "LEGAL_INTELLIGENCE_POST_VALIDATION_MODE",
        "LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_ENABLED",
        "LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_ASYNC",
        "LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_TIMEOUT_SECONDS",
        "LEGAL_INTELLIGENCE_RULE_CACHE_TTL_SECONDS",
    ]:
        monkeypatch.delenv(key, raising=False)


def test_legal_settings_resolves_ecourts_token_from_secret_name(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _clear_legal_runtime_env(monkeypatch)
    monkeypatch.setenv("LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME", "ominsights/test/ecourts-token")
    legal_config_module.get_legal_settings.cache_clear()

    requested_secret_names: list[str | None] = []

    def fake_resolve_secret(secret_name: str | None) -> str | None:
        requested_secret_names.append(secret_name)
        if secret_name == "ominsights/test/ecourts-token":
            return "resolved-ecourts-token"
        return None

    monkeypatch.setattr(legal_config_module, "_resolve_secret_env_value", fake_resolve_secret)

    try:
        settings = legal_config_module.get_legal_settings()
    finally:
        legal_config_module.get_legal_settings.cache_clear()

    assert settings.ecourts_india_api_token == "resolved-ecourts-token"
    assert "ominsights/test/ecourts-token" in requested_secret_names


def test_legal_settings_prefers_direct_ecourts_token_over_secret(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _clear_legal_runtime_env(monkeypatch)
    monkeypatch.setenv("LEGAL_ECOURTS_INDIA_API_TOKEN", "direct-ecourts-token")
    monkeypatch.setenv("LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME", "ominsights/test/ecourts-token")
    legal_config_module.get_legal_settings.cache_clear()

    requested_secret_names: list[str | None] = []

    def fake_resolve_secret(secret_name: str | None) -> str | None:
        requested_secret_names.append(secret_name)
        if secret_name == "ominsights/test/ecourts-token":
            return "resolved-ecourts-token"
        return None

    monkeypatch.setattr(legal_config_module, "_resolve_secret_env_value", fake_resolve_secret)

    try:
        settings = legal_config_module.get_legal_settings()
    finally:
        legal_config_module.get_legal_settings.cache_clear()

    assert settings.ecourts_india_api_token == "direct-ecourts-token"
    assert "ominsights/test/ecourts-token" not in requested_secret_names


def test_legal_settings_allows_strict_runtime_without_provider_when_disabled(monkeypatch, tmp_path):
    """Non-provider Legal deployments can still boot strict worker/service code."""
    monkeypatch.chdir(tmp_path)
    _clear_legal_runtime_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("LEGAL_PROVIDER_SYNC_ENABLED", "false")
    legal_config_module.get_legal_settings.cache_clear()

    try:
        settings = legal_config_module.get_legal_settings()
    finally:
        legal_config_module.get_legal_settings.cache_clear()

    assert settings.is_strict_environment is True
    assert settings.provider_sync_enabled is False
    assert settings.ecourts_india_api_token is None


def test_legal_settings_fails_fast_when_provider_sync_enabled_in_strict_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _clear_legal_runtime_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "prod")
    legal_config_module.get_legal_settings.cache_clear()

    try:
        with pytest.raises(ValueError) as exc_info:
            legal_config_module.get_legal_settings()
    finally:
        legal_config_module.get_legal_settings.cache_clear()

    assert "LEGAL_ECOURTS_INDIA_API_TOKEN" in str(exc_info.value)


def test_legal_settings_reads_legal_intelligence_flags(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _clear_legal_runtime_env(monkeypatch)
    monkeypatch.setenv("LEGAL_INTELLIGENCE_KILL_ALL", "true")
    monkeypatch.setenv("LEGAL_INTELLIGENCE_PRE_CLASSIFICATION_ENABLED", "false")
    monkeypatch.setenv("LEGAL_INTELLIGENCE_POST_VALIDATION_ENABLED", "false")
    monkeypatch.setenv("LEGAL_INTELLIGENCE_POST_VALIDATION_MODE", "warn")
    monkeypatch.setenv("LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_ENABLED", "false")
    monkeypatch.setenv("LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_ASYNC", "false")
    monkeypatch.setenv("LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_TIMEOUT_SECONDS", "17")
    monkeypatch.setenv("LEGAL_INTELLIGENCE_RULE_CACHE_TTL_SECONDS", "42")
    legal_config_module.get_legal_settings.cache_clear()

    try:
        settings = legal_config_module.get_legal_settings()
    finally:
        legal_config_module.get_legal_settings.cache_clear()

    assert settings.legal_intelligence_kill_all is True
    assert settings.legal_intelligence_pre_classification_enabled is False
    assert settings.legal_intelligence_post_validation_enabled is False
    assert settings.legal_intelligence_post_validation_mode == "warn"
    assert settings.legal_intelligence_faithfulness_judge_enabled is False
    assert settings.legal_intelligence_faithfulness_judge_async is False
    assert settings.legal_intelligence_faithfulness_judge_timeout_seconds == 17
    assert settings.legal_intelligence_rule_cache_ttl_seconds == 42


def test_legal_settings_rejects_non_positive_faithfulness_judge_timeout():
    with pytest.raises(ValueError):
        LegalVerticalSettings(LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_TIMEOUT_SECONDS=0)


def test_legal_pdf_timeout_accepts_explicit_legal_env_name():
    settings = LegalVerticalSettings(LEGAL_ORDER_PDF_CONVERSION_TIMEOUT_SECONDS=45)

    assert settings.order_pdf_conversion_timeout_seconds == 45


def test_legal_matter_ai_summary_settings_accept_explicit_legal_env_names():
    settings = LegalVerticalSettings(
        LEGAL_MATTER_AI_SUMMARY_QUEUE_URL="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo",
        LEGAL_MATTER_AI_SUMMARY_LOCAL_WORKER_ENABLED=True,
        LEGAL_MATTER_AI_SUMMARY_CE_TIMEOUT_SECONDS=60,
        LEGAL_MATTER_AI_SUMMARY_CE_SCHEMA_RETRY_ATTEMPTS=1,
        LEGAL_MATTER_AI_SUMMARY_SCHEMA_REPAIR_ENABLED=True,
        LEGAL_MATTER_AI_SUMMARY_SCHEMA_REPAIR_MAX_ATTEMPTS=1,
        LEGAL_MATTER_AI_SUMMARY_INTELLIGENCE_PACKET_MAX_CHARS=5000,
        LEGAL_MATTER_AI_SUMMARY_SOURCE_PACKET_MAX_CHARS=9000,
    )

    assert settings.matter_ai_summary_queue_url.endswith("legal-summary.fifo")
    assert settings.matter_ai_summary_local_worker_enabled is True
    assert settings.matter_ai_summary_ce_timeout_seconds == 60
    assert settings.matter_ai_summary_ce_schema_retry_attempts == 1
    assert settings.matter_ai_summary_schema_repair_enabled is True
    assert settings.matter_ai_summary_schema_repair_max_attempts == 1
    assert settings.matter_ai_summary_intelligence_packet_max_chars == 5000
    assert settings.matter_ai_summary_source_packet_max_chars == 9000


def test_legal_obligation_review_settings_accept_explicit_legal_env_names():
    settings = LegalVerticalSettings(
        LEGAL_OBLIGATION_REVIEW_QUEUE_URL="https://sqs.ap-south-1.amazonaws.com/123/legal-obligation-review.fifo",
        LEGAL_OBLIGATION_REVIEW_LOCAL_WORKER_ENABLED=True,
        LEGAL_OBLIGATION_REVIEW_CE_TIMEOUT_SECONDS=75,
        LEGAL_OBLIGATION_REVIEW_SOURCE_PACKET_MAX_CHARS=42000,
    )

    assert settings.obligation_review_queue_url.endswith("legal-obligation-review.fifo")
    assert settings.obligation_review_local_worker_enabled is True
    assert settings.obligation_review_ce_timeout_seconds == 75
    assert settings.obligation_review_source_packet_max_chars == 42000


def test_env_example_uses_live_legal_summary_packet_cap_names():
    """The tracked example must teach the same cap names the Legal config reads."""

    env_example = Path(".env.example").read_text()

    assert "LEGAL_MATTER_AI_SUMMARY_BRIEF_MAX_CHARS" not in env_example
    assert "LEGAL_MATTER_AI_SUMMARY_INTELLIGENCE_PACKET_MAX_CHARS=32000" in env_example
    assert "LEGAL_MATTER_AI_SUMMARY_SOURCE_PACKET_MAX_CHARS=50000" in env_example
    assert "LEGAL_OBLIGATION_REVIEW_QUEUE_URL=" in env_example
    assert "LEGAL_OBLIGATION_REVIEW_CE_TIMEOUT_SECONDS=90" in env_example
    assert "LEGAL_OBLIGATION_REVIEW_SOURCE_PACKET_MAX_CHARS=50000" in env_example
