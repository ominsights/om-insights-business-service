from types import SimpleNamespace

import pytest

from adapters.verticals.legal.ecourts_india_adapter import EcourtsIndiaCourtDataAdapter
from adapters.verticals.legal.exceptions import LegalProviderError
from adapters.verticals.legal.indian_kanoon_adapter import (
    IndianKanoonLegalResearchAdapter,
)


def test_ecourts_raw_snapshot_redaction_handles_secret_key_variants():
    adapter = EcourtsIndiaCourtDataAdapter(
        SimpleNamespace(
            legal_ecourts_india_base_url="https://example.invalid",
            legal_ecourts_india_timeout_seconds=1,
            legal_ecourts_india_api_token=None,
            legal_ecourts_india_auth_mode="bearer",
            legal_ecourts_india_api_key_query_param="api_key",
        )
    )

    redacted = adapter._redact(
        {
            "case": {"cnr": "ABC"},
            "access_token": "secret",
            "apiKey": "secret",
            "nested": {"password_hash": "secret", "credentialValue": "secret"},
        }
    )

    assert redacted["case"] == {"cnr": "ABC"}
    assert redacted["access_token"] == "[REDACTED]"
    assert redacted["apiKey"] == "[REDACTED]"
    assert redacted["nested"]["password_hash"] == "[REDACTED]"
    assert redacted["nested"]["credentialValue"] == "[REDACTED]"


def test_indian_kanoon_raw_snapshot_redaction_handles_secret_key_variants():
    adapter = IndianKanoonLegalResearchAdapter(
        SimpleNamespace(
            legal_indian_kanoon_base_url="https://example.invalid",
            legal_indian_kanoon_timeout_seconds=1,
            legal_indian_kanoon_api_token=None,
        )
    )

    redacted = adapter._redact(
        {
            "title": "Judgment",
            "Authorization": "secret",
            "refreshToken": "secret",
            "nested": [{"api_key": "secret", "safe": "value"}],
        }
    )

    assert redacted["title"] == "Judgment"
    assert redacted["Authorization"] == "[REDACTED]"
    assert redacted["refreshToken"] == "[REDACTED]"
    assert redacted["nested"] == [{"api_key": "[REDACTED]", "safe": "value"}]


@pytest.mark.asyncio
async def test_ecourts_missing_token_uses_product_safe_message():
    adapter = EcourtsIndiaCourtDataAdapter(
        SimpleNamespace(
            legal_ecourts_india_base_url="https://example.invalid",
            legal_ecourts_india_timeout_seconds=1,
            legal_ecourts_india_api_token=None,
            legal_ecourts_india_auth_mode="bearer",
            legal_ecourts_india_api_key_query_param="api_key",
        )
    )

    with pytest.raises(LegalProviderError) as exc_info:
        await adapter.fetch_case_by_cnr("DLHC010001232026", request_id="test-request")

    assert exc_info.value.code == "LEGAL_PROVIDER_NOT_CONFIGURED"
    assert (
        exc_info.value.message
        == "Court data provider is not configured for this environment."
    )
    assert "credentials" not in exc_info.value.message.lower()


@pytest.mark.asyncio
async def test_indian_kanoon_missing_token_uses_product_safe_message():
    adapter = IndianKanoonLegalResearchAdapter(
        SimpleNamespace(
            legal_indian_kanoon_base_url="https://example.invalid",
            legal_indian_kanoon_timeout_seconds=1,
            legal_indian_kanoon_api_token=None,
        )
    )

    with pytest.raises(LegalProviderError) as exc_info:
        await adapter.search_authorities("contract", request_id="test-request")

    assert exc_info.value.code == "LEGAL_PROVIDER_NOT_CONFIGURED"
    assert (
        exc_info.value.message
        == "Legal research provider is not configured for this environment."
    )
    assert "credentials" not in exc_info.value.message.lower()
