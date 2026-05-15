import pytest
from fastapi import HTTPException

from api.v1.internal.dependencies import verify_internal_service_key
from security.internal_service_auth import (
    INTERNAL_SERVICE_KEY_HEADER,
    require_internal_service_request,
)


class _Settings:
    def __init__(self, environment: str, internal_service_api_key: str | None):
        self.environment = environment
        self.internal_service_api_key = internal_service_api_key


def test_require_internal_service_request_allows_missing_key_in_non_production(
    monkeypatch,
):
    def _get_settings():
        return _Settings(environment="development", internal_service_api_key="")

    monkeypatch.setattr("security.internal_service_auth.get_settings", _get_settings)
    require_internal_service_request({})  # should not raise


def test_require_internal_service_request_rejects_in_strict_environment_if_not_configured(
    monkeypatch,
):
    def _get_settings():
        return _Settings(environment="production", internal_service_api_key="")

    monkeypatch.setattr("security.internal_service_auth.get_settings", _get_settings)

    try:
        require_internal_service_request({})
        assert False, "Expected InternalServiceAuthError"
    except Exception as exc:
        assert exc.__class__.__name__ == "InternalServiceAuthError"


def test_require_internal_service_request_matches_headers_case_insensitively(
    monkeypatch,
):
    def _get_settings():
        return _Settings(
            environment="production", internal_service_api_key="secret-key"
        )

    monkeypatch.setattr("security.internal_service_auth.get_settings", _get_settings)
    require_internal_service_request(
        {INTERNAL_SERVICE_KEY_HEADER.lower(): "secret-key", "Other": "1"}
    )


@pytest.mark.asyncio
async def test_verify_internal_service_key_returns_401_for_invalid_key(monkeypatch):
    def _get_settings():
        return _Settings(
            environment="production", internal_service_api_key="expected-key"
        )

    monkeypatch.setattr("security.internal_service_auth.get_settings", _get_settings)

    with pytest.raises(HTTPException) as exc:
        await verify_internal_service_key("wrong-key")

    assert exc.value.status_code == 401
    assert exc.value.detail["code"] == "UNAUTHORIZED"


@pytest.mark.asyncio
async def test_verify_internal_service_key_allows_valid_key(monkeypatch):
    def _get_settings():
        return _Settings(
            environment="production", internal_service_api_key="expected-key"
        )

    monkeypatch.setattr("security.internal_service_auth.get_settings", _get_settings)
    await verify_internal_service_key("expected-key")
