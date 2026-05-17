from types import SimpleNamespace

import pytest

from adapters.verticals.legal.ecourts_india import (
    EcourtsIndiaCourtDataAdapter as RawEcourtsIndiaCourtDataAdapter,
)
from adapters.verticals.legal.indian_kanoon_adapter import (
    IndianKanoonLegalResearchAdapter as RawIndianKanoonLegalResearchAdapter,
)
from services.verticals.legal.errors import LegalProviderError
from services.verticals.legal.providers.ecourts_india import (
    EcourtsIndiaCourtDataProvider,
)
from services.verticals.legal.providers.indian_kanoon import (
    IndianKanoonLegalResearchProvider,
)


def _ecourts_provider(settings) -> EcourtsIndiaCourtDataProvider:
    """Build the Legal-owned eCourts provider used by redaction tests."""
    return EcourtsIndiaCourtDataProvider(RawEcourtsIndiaCourtDataAdapter(settings))


def _indian_kanoon_provider(settings) -> IndianKanoonLegalResearchProvider:
    """Build the Legal-owned Indian Kanoon provider used by redaction tests."""
    return IndianKanoonLegalResearchProvider(
        RawIndianKanoonLegalResearchAdapter(settings)
    )


def test_ecourts_raw_snapshot_redaction_handles_secret_key_variants():
    adapter = _ecourts_provider(
        SimpleNamespace(
            ecourts_india_base_url="https://example.invalid",
            ecourts_india_timeout_seconds=1,
            ecourts_india_api_token=None,
            ecourts_india_auth_mode="bearer",
            ecourts_india_api_key_query_param="api_key",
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
    adapter = _indian_kanoon_provider(
        SimpleNamespace(
            indian_kanoon_base_url="https://example.invalid",
            indian_kanoon_timeout_seconds=1,
            indian_kanoon_api_token=None,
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
    adapter = _ecourts_provider(
        SimpleNamespace(
            ecourts_india_base_url="https://example.invalid",
            ecourts_india_timeout_seconds=1,
            ecourts_india_api_token=None,
            ecourts_india_auth_mode="bearer",
            ecourts_india_api_key_query_param="api_key",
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
    adapter = _indian_kanoon_provider(
        SimpleNamespace(
            indian_kanoon_base_url="https://example.invalid",
            indian_kanoon_timeout_seconds=1,
            indian_kanoon_api_token=None,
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
