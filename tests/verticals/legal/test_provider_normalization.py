from datetime import datetime, timezone

import httpx
import pytest

from api.verticals.legal.adapters import EcourtsIndiaCourtDataAdapter, IndianKanoonLegalResearchAdapter
from api.verticals.legal.adapters.exceptions import LegalProviderError
from api.verticals.legal.models import LegalProviderTrustState
from config.settings import Settings


def test_ecourts_case_detail_normalizes_sparse_payload_without_crashing():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "DLHC010001232024",
            "courtName": "Delhi High Court",
            "caseType": "Writ Petition",
            "petitioners": [{"name": "A"}],
            "respondents": [{"name": "B"}],
            "hearingHistory": [{"date": "2026-04-01", "purpose": "Arguments"}],
            "judgmentOrders": [{"filename": "order.pdf", "orderDate": "2026-04-01"}],
        },
        "meta": {"requestId": "req_123"},
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=True)

    assert result["matter"].cnr_number == "DLHC010001232024"
    assert result["matter"].court_type == "high_court"
    assert result["matter"].title == "A vs B"
    assert len(result["timeline_events"]) == 1
    assert len(result["orders"]) == 1
    assert result["snapshot"].raw_payload is not None
    assert result["warnings"]


def test_ecourts_initial_import_does_not_emit_baseline_change_signals():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "DLHC010001232024",
            "courtName": "Delhi High Court",
            "caseType": "Writ Petition",
            "caseStatus": "PENDING",
            "nextHearingDate": "2026-04-01",
            "petitioners": ["A"],
            "respondents": ["B"],
            "judgmentOrders": [{"filename": "order.pdf", "orderDate": "2026-04-01"}],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].next_date == "2026-04-01"
    assert result["orders"]
    assert result["change_signals"] == []


def test_ecourts_business_on_date_only_payload_is_not_treated_as_not_found():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "DLHC010001232024",
            "caseStatus": "PENDING",
            "petitioners": ["Alpha"],
            "respondents": ["Beta"],
            "businessOnDateEntries": [
                {
                    "businessOnDate": "2026-04-01",
                    "business": "Matter adjourned for reply. List on 2026-04-15.",
                }
            ],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].status == "PENDING"
    assert len(result["timeline_events"]) == 1
    assert "adjourned for reply" in (result["timeline_events"][0].description or "")


def test_ecourts_case_title_prefers_parties_over_generic_provider_title():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "DLHC010001232024",
            "courtName": "Delhi High Court",
            "caseType": "Writ Petition",
            "title": "Prepare hearing",
            "petitioners": ["Alpha"],
            "respondents": ["Beta"],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].title == "Alpha vs Beta"


def test_ecourts_order_url_normalization_drops_unsupported_provider_urls():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "DLHC010001232024",
            "courtName": "Delhi High Court",
            "caseType": "Writ Petition",
            "petitioners": ["Alpha"],
            "respondents": ["Beta"],
            "judgmentOrders": [
                {"orderId": "safe", "orderUrl": "/orders/safe.pdf"},
                {"orderId": "bad", "orderUrl": "javascript:alert(1)"},
                {"orderId": "evil", "orderUrl": "https://evil.example/orders/source.pdf"},
            ],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["orders"][0].order_url == f"{adapter._base_url}/orders/safe.pdf"
    assert result["orders"][1].order_url is None
    assert result["orders"][2].order_url is None


def test_ecourts_bare_order_url_is_filename_not_openable_pdf_url():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "APGU000054682016",
            "courtName": "District Court",
            "caseType": "Civil Suit",
            "petitioners": ["Alpha"],
            "respondents": ["Beta"],
            "judgmentOrders": [
                {"orderId": "order-1", "orderUrl": "order-1.pdf", "orderDate": "2023-05-04"},
            ],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["orders"][0].filename == "order-1.pdf"
    assert result["orders"][0].order_url is None
    assert result["orders"][0].pdf_status == "pending"


def test_ecourts_disposed_case_does_not_surface_stale_next_date():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "APHC010571632023",
            "courtName": "APHC",
            "caseType": "WP_C",
            "caseStatus": "DISPOSED",
            "nextHearingDate": "2023-05-04",
            "petitioners": ["A"],
            "respondents": ["B"],
            "judgmentOrders": [{"filename": "final-order.pdf", "orderDate": "2023-05-04"}],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].status == "DISPOSED"
    assert result["matter"].next_date is None
    assert result["orders"]
    assert result["change_signals"] == []
    assert all(warning.field != "next_date" for warning in result["warnings"])


def test_ecourts_case_status_prefers_court_status_over_provider_status():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    raw = {
        "data": {
            "status": "active",
            "courtCaseData": {
                "cnr": "APGU000054682016",
                "courtName": "District Court",
                "caseType": "AS",
                "caseStatus": "DISPOSED",
                "nextHearingDate": "2023-05-04",
                "petitioners": ["A"],
                "respondents": ["B"],
            },
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_refresh", include_raw=False)

    assert result["matter"].status == "DISPOSED"
    assert result["matter"].next_date is None


def test_ecourts_timeline_merges_rich_business_with_compact_history():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "APGU000054682016",
            "courtName": "District Court",
            "caseType": "AS",
            "caseStatus": "PENDING",
            "petitioners": ["A"],
            "respondents": ["B"],
            "historyOfCaseHearings": [
                {
                    "businessOnDate": "2023-03-10",
                    "hearingDate": "2023-03-21",
                    "purposeOfListing": "HEARING",
                    "judge": "Prl. District and Sessions Judge",
                }
            ],
            "businessOnDateEntries": [
                {
                    "businessOnDate": "2023-03-10",
                    "business": "For hearing, at request of appellant counsel adjourned on payment of costs of Rs.100/- payable to contesting respondents.",
                }
            ],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)
    event = result["timeline_events"][0]

    assert event.event_date == "2023-03-10"
    assert event.title == "HEARING"
    assert event.next_hearing_date == "2023-03-21"
    assert "payment of costs" in event.description
    assert "Prl. District" in event.description
    assert event.source_ref.startswith("business_on_date:")


def test_ecourts_rate_limit_maps_to_safe_provider_error():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    response = httpx.Response(429, headers={"Retry-After": "12"}, json={"error": "slow down"})

    with pytest.raises(LegalProviderError) as exc_info:
        adapter._json_or_error(response, request_id="test-request", method="GET")

    assert exc_info.value.code == "LEGAL_PROVIDER_RATE_LIMITED"
    assert exc_info.value.retry_after_seconds == 12
    assert "slow down" not in exc_info.value.message


def test_indian_kanoon_rate_limit_preserves_retry_after_without_leaking_body():
    adapter = IndianKanoonLegalResearchAdapter(Settings(legal_indian_kanoon_api_token="token"))
    response = httpx.Response(429, headers={"Retry-After": "12"}, json={"error": "slow down"})

    with pytest.raises(LegalProviderError) as exc_info:
        adapter._json_or_error(response)

    assert exc_info.value.code == "LEGAL_PROVIDER_RATE_LIMITED"
    assert exc_info.value.retry_after_seconds == 12
    assert "slow down" not in exc_info.value.message


def test_ecourts_case_detail_uses_live_next_hearing_alias_without_false_warning():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "APHC010571632023",
            "courtName": "APHC",
            "caseType": "WP_C",
            "caseStatus": "PENDING",
            "stageOfCase": "ADMISSION",
            "nextHearingDate": "2026-02-16",
            "petitioners": ["A"],
            "respondents": ["B"],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].next_date == "2026-02-16"
    assert all(warning.field != "next_date" for warning in result["warnings"])


def test_ecourts_empty_case_detail_maps_to_not_found():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))

    with pytest.raises(LegalProviderError) as exc_info:
        adapter._normalize_case_detail(
            {"data": {"message": "No record found"}},
            request_kind="case_by_cnr",
            include_raw=False,
        )

    assert exc_info.value.code == "LEGAL_PROVIDER_NOT_FOUND"


def test_ecourts_refresh_request_snapshot_preserves_ack_payload():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    raw = {"data": {"message": "refresh queued", "retryAfterSeconds": 12}, "meta": {"requestId": "req_refresh"}}

    snapshot = adapter._snapshot(
        raw=raw,
        normalized={"status": "refresh_requested", "cnr_number": "APGU000054682016"},
        request_kind="case_refresh_request",
        include_raw=True,
        warnings=[],
    )

    assert snapshot.provider_request_id == "req_refresh"
    assert snapshot.raw_payload == raw


def test_ecourts_json_accepts_array_payloads_for_court_structure():
    adapter = EcourtsIndiaCourtDataAdapter(Settings(legal_ecourts_india_api_token="token"))
    response = httpx.Response(200, json=[{"state": "Andhra Pradesh"}])

    payload = adapter._json_or_error(response, request_id="test-request", method="GET")

    assert payload == [{"state": "Andhra Pradesh"}]


def test_indian_kanoon_search_result_marks_missing_source_as_cannot_determine():
    adapter = IndianKanoonLegalResearchAdapter(Settings(legal_indian_kanoon_api_token="token"))

    result = adapter._search_result({"tid": 123, "title": "Example Case", "headline": "Important point"})

    assert result.document_id == "123"
    assert result.trust_state == LegalProviderTrustState.cannot_determine
    assert result.source_warnings[0].code == "COURT_SOURCE_MISSING"


def test_indian_kanoon_document_normalizes_citations():
    adapter = IndianKanoonLegalResearchAdapter(Settings(legal_indian_kanoon_api_token="token"))

    document = adapter._document(
        "123",
        {
            "tid": 123,
            "title": "Example Case",
            "docsource": "Supreme Court of India",
            "doc": "<p>Body</p>",
            "citeList": [{"tid": 456, "title": "Cited Case", "docsource": "Delhi High Court"}],
            "citedbyList": [{"tid": 789, "title": "Later Case"}],
        },
    )

    assert document.document_id == "123"
    assert document.trust_state == LegalProviderTrustState.ai_extracted_needs_review
    assert document.citations[0].document_id == "456"
    assert document.cited_by[0].document_id == "789"


def test_indian_kanoon_document_normalizes_live_cites_keys():
    adapter = IndianKanoonLegalResearchAdapter(Settings(legal_indian_kanoon_api_token="token"))

    document = adapter._document(
        "123",
        {
            "tid": 123,
            "title": "Example Case",
            "docsource": "Bangalore District Court",
            "doc": "<p>Body</p>",
            "cites": [{"tid": 456, "title": "The Negotiable Instruments Act, 1881"}],
            "citedby": [{"tid": 789, "title": "Later Case"}],
        },
    )

    assert document.citations[0].title == "The Negotiable Instruments Act, 1881"
    assert document.cited_by[0].document_id == "789"


def test_provider_snapshot_redacts_secret_like_keys():
    adapter = IndianKanoonLegalResearchAdapter(Settings(legal_indian_kanoon_api_token="token"))

    snapshot = adapter._snapshot(
        raw={"token": "secret", "nested": {"Authorization": "Token secret"}},
        normalized={"ok": True},
        request_kind="authority_search",
        include_raw=True,
        warnings=[],
    )

    assert snapshot.created_at <= datetime.now(timezone.utc)
    assert snapshot.raw_payload == {"token": "[REDACTED]", "nested": {"Authorization": "[REDACTED]"}}
