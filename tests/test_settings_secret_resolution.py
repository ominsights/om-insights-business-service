import pytest

from config import settings as settings_module


def _clear_runtime_env(monkeypatch):
    for key in [
        "ENVIRONMENT",
        "MONGODB_URI",
        "MONGODB_SECRET_NAME",
        "JWT_SECRET_KEY",
        "JWT_SECRET",
        "JWT_SECRET_NAME",
        "JWT_PRIVATE_KEY",
        "JWT_PUBLIC_KEY",
        "FRONTEND_URL",
        "CONTEXT_ENGINE_URL",
        "CONTEXT_ENGINE_API_KEY",
        "CE_API_KEY",
        "CONTEXT_ENGINE_API_KEY_SECRET_NAME",
        "INTERNAL_SERVICE_API_KEY",
        "BS_INTERNAL_API_KEY",
        "INTERNAL_SERVICE_API_KEY_SECRET_NAME",
        "LEGAL_ECOURTS_INDIA_API_TOKEN",
        "LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME",
        "FILE_STORAGE_TYPE",
        "RAZORPAY_TEST_MODE",
        "RAZORPAY_KEY_ID",
        "RAZORPAY_KEY_SECRET",
        "RAZORPAY_KEY_SECRET_NAME",
        "RAZORPAY_WEBHOOK_SECRET",
        "RAZORPAY_WEBHOOK_SECRET_NAME",
    ]:
        monkeypatch.delenv(key, raising=False)


def test_get_settings_resolves_ecourts_token_from_secret_name(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LEGAL_ECOURTS_INDIA_API_TOKEN", raising=False)
    monkeypatch.setenv(
        "LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME", "ominsights/test/ecourts-token"
    )
    settings_module.get_settings.cache_clear()

    requested_secret_names: list[str | None] = []

    def fake_resolve_secret(secret_name: str | None) -> str | None:
        requested_secret_names.append(secret_name)
        if secret_name == "ominsights/test/ecourts-token":
            return "resolved-ecourts-token"
        return None

    monkeypatch.setattr(
        settings_module, "_resolve_secret_env_value", fake_resolve_secret
    )

    try:
        settings = settings_module.get_settings()
    finally:
        settings_module.get_settings.cache_clear()

    assert settings.legal_ecourts_india_api_token == "resolved-ecourts-token"
    assert "ominsights/test/ecourts-token" in requested_secret_names


def test_get_settings_prefers_direct_ecourts_token_over_secret(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LEGAL_ECOURTS_INDIA_API_TOKEN", "direct-ecourts-token")
    monkeypatch.setenv(
        "LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME", "ominsights/test/ecourts-token"
    )
    settings_module.get_settings.cache_clear()

    requested_secret_names: list[str | None] = []

    def fake_resolve_secret(secret_name: str | None) -> str | None:
        requested_secret_names.append(secret_name)
        if secret_name == "ominsights/test/ecourts-token":
            return "resolved-ecourts-token"
        return None

    monkeypatch.setattr(
        settings_module, "_resolve_secret_env_value", fake_resolve_secret
    )

    try:
        settings = settings_module.get_settings()
    finally:
        settings_module.get_settings.cache_clear()

    assert settings.legal_ecourts_india_api_token == "direct-ecourts-token"
    assert "ominsights/test/ecourts-token" not in requested_secret_names


def test_get_settings_defaults_local_development_to_local_file_storage(
    monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)
    _clear_runtime_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "local")
    settings_module.get_settings.cache_clear()

    try:
        settings = settings_module.get_settings()
    finally:
        settings_module.get_settings.cache_clear()

    assert settings.file_storage_type == "local"


def test_get_settings_preserves_production_s3_storage_default(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    _clear_runtime_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("MONGODB_URI", "mongodb://localhost:27017")
    monkeypatch.setenv("JWT_SECRET_KEY", "unit-test-secret")
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.test")
    monkeypatch.setenv("CONTEXT_ENGINE_URL", "http://context-engine.local")
    monkeypatch.setenv("CONTEXT_ENGINE_API_KEY", "unit-test-ce-key")
    monkeypatch.setenv("INTERNAL_SERVICE_API_KEY", "unit-test-internal-key")
    monkeypatch.setenv("LEGAL_ECOURTS_INDIA_API_TOKEN", "unit-test-ecourts-key")
    settings_module.get_settings.cache_clear()

    try:
        settings = settings_module.get_settings()
    finally:
        settings_module.get_settings.cache_clear()

    assert settings.file_storage_type == "s3"


def test_get_settings_fails_fast_for_missing_strict_environment_credentials(
    monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)
    _clear_runtime_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "prod")
    settings_module.get_settings.cache_clear()

    try:
        with pytest.raises(ValueError) as exc_info:
            settings_module.get_settings()
    finally:
        settings_module.get_settings.cache_clear()

    message = str(exc_info.value)
    assert "MONGODB_URI or MONGODB_SECRET_NAME" in message
    assert "JWT_SECRET_KEY or JWT_SECRET_NAME" in message
    assert "FRONTEND_URL" in message
    assert "CONTEXT_ENGINE_API_KEY or CONTEXT_ENGINE_API_KEY_SECRET_NAME" in message
    assert "INTERNAL_SERVICE_API_KEY or INTERNAL_SERVICE_API_KEY_SECRET_NAME" in message
    assert (
        "LEGAL_ECOURTS_INDIA_API_TOKEN or LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME"
        in message
    )


def test_get_settings_accepts_required_strict_environment_credentials(
    monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)
    _clear_runtime_env(monkeypatch)
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("MONGODB_URI", "mongodb://localhost:27017")
    monkeypatch.setenv("JWT_SECRET_KEY", "unit-test-secret")
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.test")
    monkeypatch.setenv("CONTEXT_ENGINE_URL", "http://context-engine.local")
    monkeypatch.setenv("CONTEXT_ENGINE_API_KEY", "unit-test-ce-key")
    monkeypatch.setenv("INTERNAL_SERVICE_API_KEY", "unit-test-internal-key")
    monkeypatch.setenv("LEGAL_ECOURTS_INDIA_API_TOKEN", "unit-test-ecourts-key")
    settings_module.get_settings.cache_clear()

    try:
        settings = settings_module.get_settings()
    finally:
        settings_module.get_settings.cache_clear()

    assert settings.is_strict_environment is True
    assert settings.context_engine_auth_headers == {"X-API-Key": "unit-test-ce-key"}
