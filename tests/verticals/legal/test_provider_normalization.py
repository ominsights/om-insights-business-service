from datetime import datetime, timezone

import httpx
import pytest

from adapters.verticals.legal.ecourts_india import (
    EcourtsIndiaCourtDataAdapter as RawEcourtsIndiaCourtDataAdapter,
)
from models.verticals.legal import (
    LegalTimelineEventResponse,
    is_disposed_court_status,
    normalize_court_status,
)
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.errors import LegalProviderError
from services.verticals.legal.policies.case_lifecycle import build_case_lifecycle_signal
from services.verticals.legal.policies.court_practitioner_signals import (
    status_text_as_proceeding_stage,
)
from services.verticals.legal.policies.provider_identity import (
    provider_filename_key,
    strip_cnr_filename_prefix,
)
from services.verticals.legal.policies.timeline_intelligence import (
    classify_timeline_context,
)
from services.verticals.legal.providers.ecourts_india import (
    EcourtsIndiaCourtDataProvider,
)
from services.verticals.legal.providers.ecourts_india.freshness import (
    EcourtsRefreshFreshnessBaseline,
    EcourtsRefreshFreshnessObservation,
    evaluate_refresh_freshness,
)


def _ecourts_provider(
    settings: LegalVerticalSettings,
) -> EcourtsIndiaCourtDataProvider:
    """Build the Legal-owned provider used by normalization tests."""
    return EcourtsIndiaCourtDataProvider(RawEcourtsIndiaCourtDataAdapter(settings))


def _raw_ecourts_adapter(settings: LegalVerticalSettings):
    """Build the thin raw HTTP adapter for transport-only tests."""
    return RawEcourtsIndiaCourtDataAdapter(settings)


def test_ecourts_truncates_long_court_business_without_breaking_sync():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    long_business = "ADJOURNED for filing detailed objections. " * 120
    raw = {
        "data": {
            "courtCaseData": {
                "cnr": "KAHC030011922025",
                "courtName": "Karnataka High Court",
                "caseType": "WA",
                "caseStatus": "PENDING",
                "petitioners": ["Yashwanth Kumar N"],
                "respondents": ["Karnataka Power Corporation Limited"],
                "businessOnDateEntries": [
                    {
                        "date": "2025-03-17",
                        "courtOf": "Honorable Judge " * 40,
                        "business": long_business,
                        "nextPurpose": "ADJOURNED",
                    }
                ],
            }
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=True)

    event = result["timeline_events"][0]
    assert len(event.description or "") <= 2000
    assert len(event.business_text or "") <= 2000
    assert len(event.court_officer or "") <= 240
    assert len(event.source_value_excerpt or "") <= 1000
    assert result["snapshot"].raw_payload is not None


def test_ecourts_optional_evidence_absence_does_not_create_false_warnings():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "courtCaseData": {
                "cnr": "APGU1E0015662025",
                "caseStatus": "PENDING",
                "courtName": "PRL. JUNIOR CIVIL JUDGE COURT",
                "caseType": "OS",
                "petitioners": ["A"],
                "respondents": ["B"],
                "nextHearingDate": "2026-06-22",
                "interlocutoryApplications": [],
                "processes": [],
                "firDetails": {},
                "caveatDetails": [],
                "notices": [],
            }
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)
    quality_warnings = result["quality"]["warnings"]

    assert result["applications"] == []
    assert result["criminal_context"] == {}
    assert result["process_events"] == []
    assert result["warnings"] == []
    assert not any(
        "fir" in str(warning).lower() or "caveat" in str(warning).lower() or "process" in str(warning).lower()
        for warning in quality_warnings
    )


def test_ecourts_compact_applications_reach_lean_payload_without_raw_debug_fields():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "courtCaseData": {
                "cnr": "HBHC010488462023",
                "caseStatus": "DISPOSED",
                "courtName": "High Court for the State of Telangana, Hyderabad",
                "caseType": "WA",
                "petitioners": ["Telangana State Public Service Commission"],
                "respondents": ["B. Prashanth"],
                "historyOfCaseHearings": [
                    {
                        "causeListType": "DAILY LIST",
                        "judge": "ABHINAND KUMAR SHAVILI , ANIL KUMAR JUKANTI",
                        "hearingDate": "2023-09-26",
                        "purposeOfListing": "FOR ADMISSION",
                    },
                    {
                        "judge": "ABHINAND KUMAR SHAVILI , ANIL KUMAR JUKANTI",
                        "businessOnDate": "2023-09-27",
                        "purposeOfListing": "Disposed",
                    },
                ],
                "judgmentOrders": [
                    {
                        "orderDate": "2023-09-27",
                        "orderType": "Final Order",
                        "orderUrl": "order-1.pdf",
                    }
                ],
                "interlocutoryApplications": [
                    {
                        "regNo": "IA/1/2023 Classification : Suspension Petition",
                        "particular": "Suspension Petition",
                        "remark": "27-09-2023",
                        "filedBy": "Telangana State Public Service Commission",
                        "filingDate": "2023-09-25",
                        "status": "Disposed",
                    }
                ],
            }
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)
    normalized_application = result["snapshot"].normalized_payload["applications"][0]

    assert result["applications"][0]["raw_keys"]
    assert normalized_application == {
        "ia_number": "IA/1/2023 Classification : Suspension Petition",
        "particular": "Suspension Petition",
        "filed_by": "Telangana State Public Service Commission",
        "filing_date": "2023-09-25",
        "status": "Disposed",
        "remark": "27-09-2023",
        "source_ref": "courtCaseData.interlocutoryApplications[0]",
        "trust_state": "ai_extracted_needs_review",
    }
    assert "source_raw_keys" not in normalized_application
    assert "raw_keys" not in normalized_application
    assert "raw_path" not in normalized_application
    assert "source_raw_path" not in normalized_application
    assert "source_raw_paths" not in normalized_application
    assert "source_value_excerpt" not in normalized_application
    assert "source_text" not in normalized_application
    assert all(
        "missing_business_detail" not in (event.context_reasons or [])
        for event in result["timeline_events"]
    )


def test_ecourts_quality_flags_provider_count_mismatch_without_fake_obligation():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "courtCaseData": {
                "cnr": "APGU1E0015662025",
                "caseStatus": "PENDING",
                "courtName": "District Court",
                "caseType": "OS",
                "petitioners": ["A"],
                "respondents": ["B"],
                "nextHearingDate": "2026-06-22",
                "iaCount": 2,
                "interlocutoryApplications": [{"regNo": "IA/1/2025", "particular": "Interim injunction"}],
            }
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["obligation_candidates"] == []
    assert result["snapshot"].normalized_payload["applications"] == [
        {
            "ia_number": "IA/1/2025",
            "particular": "Interim injunction",
            "classification": "interim_relief",
            "source_ref": "courtCaseData.interlocutoryApplications[0]",
            "trust_state": "ai_extracted_needs_review",
        }
    ]
    assert "source_text" not in result["snapshot"].normalized_payload["applications"][0]
    assert "raw_keys" not in result["snapshot"].normalized_payload["applications"][0]
    assert any(
        check["check_id"] == "ia_count_consistent"
        and check["status"] == "warning"
        and check["expected"] == 2
        and check["actual"] == 1
        for check in result["quality"]["checks"]
    )


def test_timeline_response_exposes_next_hearing_date_for_ui():
    response = LegalTimelineEventResponse(
        event_id="event-1",
        matter_id="matter-1",
        business_id="business-1",
        event_type="court_hearing",
        event_date="2026-05-11",
        title="CALL WITH IAS",
        description="IA pending call on 22-06-2026.",
        business_text="IA pending call on 22-06-2026.",
        court_officer="PRL. JR. CIVIL JUDGE",
        next_purpose="CALL WITH IAS",
        next_hearing_date="2026-06-22",
        source_type="court_data",
        review_status="unreviewed",
        trust_state="provider_verified",
        is_active=True,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    assert response.model_dump(mode="json")["next_hearing_date"] == "2026-06-22"
    assert response.model_dump(mode="json")["business_text"] == "IA pending call on 22-06-2026."


@pytest.mark.asyncio
async def test_ecourts_refresh_case_detail_returns_ack_without_blocking_on_detail_poll(
    monkeypatch,
):
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    calls: list[tuple[str, str]] = []

    async def fake_request(
        method: str,
        path: str,
        *,
        request_id: str,
        params: dict | None = None,
        auth_required: bool = True,
    ):
        calls.append((method, path))
        if method == "POST":
            return {
                "data": {
                    "cnr": "APGU1E0015662025",
                    "status": "QUEUED",
                    "message": "Case refresh request queued",
                    "estimatedTime": "5-10 seconds",
            },
            "meta": {"request_id": request_id},
        }

    monkeypatch.setattr(adapter._client, "_request", fake_request)

    result = await adapter.refresh_case_detail(
        "APGU1E0015662025",
        request_id="test-refresh",
        include_raw=True,
    )

    assert calls == [
        ("POST", "/api/partner/case/APGU1E0015662025/refresh"),
    ]
    assert result["status"] == "refresh_requested"
    assert result["snapshot"].request_kind == "case_refresh_request"
    assert result["warnings"] == []
    assert "matter" not in result


@pytest.mark.asyncio
async def test_ecourts_refresh_case_detail_evaluates_immediate_detail_freshness(
    monkeypatch,
):
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    async def fake_request(
        method: str,
        path: str,
        *,
        request_id: str,
        params: dict | None = None,
        auth_required: bool = True,
    ):
        assert method == "POST"
        assert path == "/api/partner/case/APGU1E0015662025/refresh"
        return {
            "data": {
                "courtCaseData": {
                    "cnr": "APGU1E0015662025",
                    "courtName": "PRL. JUNIOR CIVIL JUDGE COURT",
                    "caseType": "OS",
                    "caseStatus": "PENDING",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "historyOfCaseHearings": [
                        {
                            "businessOnDate": "2026-05-01",
                            "purposeOfListing": "Arguments",
                        }
                    ],
                },
                "entityInfo": {
                    "dateModified": "2026-05-01T00:00:00Z",
                },
            },
            "meta": {"request_id": request_id},
        }

    monkeypatch.setattr(adapter._client, "_request", fake_request)

    result = await adapter.refresh_case_detail(
        "APGU1E0015662025",
        request_id="test-refresh",
        include_raw=True,
        freshness_baseline={
            "baseline_provider_data_modified_at": "2026-05-01T00:00:00+00:00",
            "max_wait_seconds": 300,
        },
    )

    assert result["refresh_status"] == "refreshed_case_detail"
    assert result["court_record_facts"].provider_data_modified_at == datetime(
        2026,
        5,
        1,
        tzinfo=timezone.utc,
    )
    assert result["refresh_freshness"]["decision"] == "still_refreshing"
    assert result["refresh_freshness"]["reason"] == "provider_date_modified_not_advanced"


@pytest.mark.asyncio
async def test_ecourts_request_case_refresh_evaluates_immediate_detail_freshness(monkeypatch):
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    async def fake_request(
        method: str,
        path: str,
        *,
        request_id: str,
        params: dict | None = None,
        auth_required: bool = True,
    ):
        assert method == "POST"
        assert path == "/api/partner/case/APGU1E0015662025/refresh"
        return {
            "data": {
                "courtCaseData": {
                    "cnr": "APGU1E0015662025",
                    "courtName": "PRL. JUNIOR CIVIL JUDGE COURT",
                    "caseType": "OS",
                    "caseStatus": "PENDING",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                },
                "entityInfo": {
                    "dateModified": "2026-05-01T00:00:00Z",
                },
            },
            "meta": {"request_id": request_id},
        }

    monkeypatch.setattr(adapter._client, "_request", fake_request)

    result = await adapter.request_case_refresh(
        "APGU1E0015662025",
        request_id="test-refresh",
        include_raw=True,
        freshness_baseline={
            "baseline_provider_data_modified_at": "2026-05-01T00:00:00+00:00",
            "max_wait_seconds": 300,
        },
    )

    assert result["refresh_status"] == "refreshed_case_detail"
    assert result["refresh_freshness"]["decision"] == "still_refreshing"
    assert result["refresh_freshness"]["reason"] == "provider_date_modified_not_advanced"


def test_ecourts_refresh_freshness_accepts_advanced_provider_modified_time():
    baseline = EcourtsRefreshFreshnessBaseline(
        refresh_requested_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
        baseline_provider_data_modified_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
        baseline_source_view_hash="source-a",
    )
    observation = EcourtsRefreshFreshnessObservation(
        observed_at=datetime(2026, 5, 2, 0, 1, tzinfo=timezone.utc),
        provider_data_modified_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
        source_view_hash="source-a",
    )

    result = evaluate_refresh_freshness(baseline=baseline, observation=observation)

    assert result.decision == "freshness_proven"
    assert result.reason == "provider_date_modified_advanced"


def test_ecourts_refresh_freshness_treats_same_provider_modified_time_as_still_refreshing():
    baseline = EcourtsRefreshFreshnessBaseline(
        refresh_requested_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
        baseline_provider_data_modified_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
        baseline_source_view_hash="source-a",
        max_wait_seconds=300,
    )
    observation = EcourtsRefreshFreshnessObservation(
        observed_at=datetime(2026, 5, 2, 0, 1, tzinfo=timezone.utc),
        provider_data_modified_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
        source_view_hash="source-a",
    )

    result = evaluate_refresh_freshness(baseline=baseline, observation=observation)

    assert result.decision == "still_refreshing"
    assert result.reason == "provider_date_modified_not_advanced"


def test_ecourts_refresh_freshness_requires_saved_baseline_for_provider_modified_proof():
    baseline = EcourtsRefreshFreshnessBaseline(
        refresh_requested_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
        max_wait_seconds=300,
    )
    observation = EcourtsRefreshFreshnessObservation(
        observed_at=datetime(2026, 5, 2, 0, 1, tzinfo=timezone.utc),
        provider_data_modified_at=datetime(2026, 5, 2, 0, 1, tzinfo=timezone.utc),
        source_view_hash="source-a",
    )

    result = evaluate_refresh_freshness(baseline=baseline, observation=observation)

    assert result.decision == "still_refreshing"
    assert result.reason == "first_import_observation_without_saved_baseline"


def test_ecourts_refresh_freshness_accepts_source_view_change_when_modified_time_missing():
    baseline = EcourtsRefreshFreshnessBaseline(
        refresh_requested_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
        baseline_source_view_hash="source-a",
    )
    observation = EcourtsRefreshFreshnessObservation(
        observed_at=datetime(2026, 5, 2, 0, 1, tzinfo=timezone.utc),
        source_view_hash="source-b",
    )

    result = evaluate_refresh_freshness(baseline=baseline, observation=observation)

    assert result.decision == "freshness_proven"
    assert result.reason == "source_view_hash_changed"


def test_ecourts_generic_value_detection_preserves_legal_identifiers():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    assert adapter._normalizer._is_generic_court_value("==============================") is True
    assert adapter._normalizer._is_generic_court_value("N.A.") is True
    assert adapter._normalizer._is_generic_court_value("IA-1/2025") is False
    assert adapter._normalizer._is_generic_court_value("O.S. 459/2025") is False
    assert adapter._normalizer._is_generic_court_value("FOR REPORTING COMPLIANCE") is False


@pytest.mark.parametrize(
    ("raw_status", "expected"),
    [
        ("DISMISSED FOR DEFAULT", "disposed"),
        ("Decreed", "disposed"),
        ("Dismissed as Withdrawn", "disposed"),
        ("Abated", "disposed"),
        ("Transferred", "disposed"),
        ("Rejected", "disposed"),
        ("Allowed", "disposed"),
        ("Infructuous", "disposed"),
        ("ADMITTED", "active"),
        ("HEARD AND RESERVED", "active"),
        ("PART HEARD", "active"),
        ("LISTED", "active"),
        ("ADJOURNED SINE DIE", "active"),
        ("Stay Granted", "stayed"),
        ("Interim Stay Granted", "stayed"),
        ("Stay Allowed", "stayed"),
        ("Conditional Stay", "stayed"),
        ("Interim Stay Allowed", "stayed"),
        ("STAY VACATED", "active"),
        ("Vacated stay", "active"),
        ("STAY REFUSED", "active"),
        ("Stay Rejected", "active"),
        ("Stay Application Dismissed", "active"),
        ("Stay Petition Rejected", "active"),
        ("Stay Expired", "active"),
        ("Stay Lapsed", "active"),
        ("Stay Not Granted", "active"),
    ],
)
def test_court_status_normalization_covers_common_ecourts_disposal_terms(raw_status, expected):
    assert normalize_court_status(raw_status) == expected
    assert is_disposed_court_status(raw_status) is (expected == "disposed")


@pytest.mark.parametrize(
    ("raw_status", "expected_stage"),
    [
        ("PART HEARD", "PART HEARD"),
        ("HEARD AND RESERVED", "HEARD AND RESERVED"),
        ("ADJOURNED SINE DIE", "ADJOURNED SINE DIE"),
        ("FOR COMPLIANCE", "FOR COMPLIANCE"),
        ("ADMITTED", "ADMITTED"),
        ("LISTED", "LISTED"),
        ("PENDING", None),
        ("DISPOSED", None),
    ],
)
def test_proceeding_status_text_is_preserved_as_stage_without_becoming_main_status(raw_status, expected_stage):
    assert normalize_court_status(raw_status) in {"active", "disposed"}
    assert status_text_as_proceeding_stage(raw_status) == expected_stage


@pytest.mark.parametrize(
    "filename",
    [
        "APGU000054682016-order-1.pdf",
        "apgu000054682016-order-1.pdf",
        "ApGu000054682016-order-1.pdf",
    ],
)
def test_cnr_prefixed_provider_filenames_strip_case_insensitively(filename):
    assert strip_cnr_filename_prefix(filename) == "order-1.pdf"
    assert provider_filename_key(filename) == "order-1.pdf"


def test_case_lifecycle_prefers_order_text_for_default_dismissal():
    lifecycle = build_case_lifecycle_signal(
        {"status": "DISPOSED", "provider": "ecourts_india"},
        timeline=[
            {
                "event_date": "2023-05-04",
                "title": "Disposed",
                "description": "Appeal dismissed for default.",
                "source_order_id": "order-1",
            }
        ],
        obligations=[
            {
                "description": "Appeal is dismissed for default without costs.",
                "review_status": "verified",
                "source_order_id": "order-1",
                "source_order_document_id": "doc-1",
                "source_ref": "doc-1/Page 1",
            }
        ],
        today=datetime(2026, 5, 12, tzinfo=timezone.utc).date(),
    )

    assert lifecycle.state == "disposed"
    assert lifecycle.disposition_kind == "default_dismissal"
    assert lifecycle.event_date == "2023-05-04"
    assert lifecycle.deadline_status == "expired"
    assert lifecycle.deadline_date == "2023-06-03"
    assert "Restoration deadline has passed" in lifecycle.next_action
    assert lifecycle.confidence == "high"


def test_case_lifecycle_restoration_after_dismissal_returns_active():
    lifecycle = build_case_lifecycle_signal(
        {"status": "active", "provider": "ecourts_india", "next_date": "2026-05-20"},
        timeline=[
            {"event_date": "2024-01-10", "title": "Dismissed for default"},
            {
                "event_date": "2024-02-02",
                "title": "Restored",
                "description": "Restoration allowed.",
            },
        ],
        obligations=[],
        today=datetime(2026, 5, 12, tzinfo=timezone.utc).date(),
    )

    assert lifecycle.state == "active"
    assert lifecycle.disposition_kind is None
    assert "next listing" in lifecycle.next_action.lower()


def test_case_lifecycle_relisting_after_dismissal_returns_active():
    lifecycle = build_case_lifecycle_signal(
        {"status": "active", "provider": "ecourts_india", "next_date": "2026-05-20"},
        timeline=[
            {"event_date": "2024-01-10", "title": "Appeal dismissed for default"},
            {
                "event_date": "2024-02-02",
                "title": "Relisted",
                "description": "Case relisted for hearing.",
            },
        ],
        obligations=[],
        today=datetime(2026, 5, 12, tzinfo=timezone.utc).date(),
    )

    assert lifecycle.state == "active"
    assert lifecycle.disposition_kind is None
    assert "next listing" in lifecycle.next_action.lower()


def test_case_lifecycle_lawyer_note_can_reopen_stale_stay_status():
    lifecycle = build_case_lifecycle_signal(
        {"status": "stayed", "provider": "ecourts_india"},
        timeline=[
            {
                "event_date": "2026-05-01",
                "title": "HEARING",
                "hearing_note": "Stay vacated. Matter relisted for 20-06-2026.",
            }
        ],
        obligations=[],
        today=datetime(2026, 5, 12, tzinfo=timezone.utc).date(),
    )

    assert lifecycle.state == "active"
    assert lifecycle.disposition_kind is None
    assert "stay was vacated" in lifecycle.next_action.lower()


def test_case_lifecycle_provider_disposed_without_order_keeps_uncertainty():
    lifecycle = build_case_lifecycle_signal(
        {"status": "DISPOSED", "provider": "ecourts_india"},
        timeline=[],
        obligations=[],
    )

    assert lifecycle.state == "disposed"
    assert lifecycle.disposition_kind == "other"
    assert lifecycle.confidence == "cannot_determine"
    assert "Check the order" in lifecycle.next_action


def test_case_lifecycle_absence_without_dismissal_stays_active():
    lifecycle = build_case_lifecycle_signal(
        {"status": "active", "provider": "ecourts_india", "next_date": "2026-06-01"},
        timeline=[
            {
                "event_date": "2026-05-12",
                "title": "HEARING",
                "description": "Respondent called absent. Fresh notice ordered. Call on 01-06-2026.",
            }
        ],
        obligations=[],
        today=datetime(2026, 5, 12, tzinfo=timezone.utc).date(),
    )

    assert lifecycle.state == "active"
    assert lifecycle.disposition_kind is None
    assert "next listing" in lifecycle.next_action


def test_case_lifecycle_active_past_provider_listing_requires_verification_not_prep():
    lifecycle = build_case_lifecycle_signal(
        {"status": "active", "provider": "ecourts_india", "next_date": "2026-05-07"},
        timeline=[],
        obligations=[],
        today=datetime(2026, 5, 27, tzinfo=timezone.utc).date(),
    )

    assert lifecycle.state == "active"
    assert lifecycle.urgency == "watch"
    assert "already passed" in lifecycle.next_action
    assert "Verify the latest cause list" in lifecycle.next_action
    assert "Prepare for the next listing" not in lifecycle.next_action


def test_case_lifecycle_application_allowed_does_not_dispose_matter():
    lifecycle = build_case_lifecycle_signal(
        {"status": "active", "provider": "ecourts_india", "next_date": "2026-06-01"},
        timeline=[
            {
                "event_date": "2026-05-12",
                "title": "I.A.",
                "description": "Interlocutory application allowed. Main case posted for hearing.",
            }
        ],
        obligations=[],
    )

    assert lifecycle.state == "active"
    assert lifecycle.disposition_kind is None


def test_case_lifecycle_no_compromise_and_issues_settled_for_trial_stays_active():
    lifecycle = build_case_lifecycle_signal(
        {"status": "PENDING", "provider": "ecourts_india", "next_date": "2026-05-14"},
        timeline=[
            {
                "event_date": "2021-01-22",
                "title": "ISSUES",
                "description": (
                    "Both counsel reported no compromise through V.C., Hence, "
                    "suit is posted for hearing of issues. Call on 22-2-2021"
                ),
            },
            {
                "event_date": "2021-02-22",
                "title": "FOR TRIAL",
                "description": (
                    "Conciliation not effected. It is represented by both sides that "
                    "there are no chances for amicable settlement of the suit dispute "
                    "before Lok-adalat and as such the suit may be posted for trial "
                    "after framing necessary issues. The following have been settled "
                    "for trial. Issues framed. For trial, call on 01-04-2021."
                ),
            },
            {
                "event_date": "2026-05-07",
                "title": "CALL WITH IAS",
                "description": "IA pending call on 14-05-2026. For counter of R1.",
            },
        ],
        today=datetime(2026, 5, 12, tzinfo=timezone.utc).date(),
    )

    assert lifecycle.state == "active"
    assert lifecycle.disposition_kind is None
    assert "next listing" in lifecycle.next_action


def test_case_lifecycle_affirmative_compromise_does_not_override_current_pending_status():
    lifecycle = build_case_lifecycle_signal(
        {"status": "PENDING", "provider": "ecourts_india", "next_date": "2026-06-01"},
        timeline=[
            {
                "event_date": "2026-05-12",
                "title": "Lok Adalat",
                "description": "Matter settled before Lok Adalat. Compromise recorded.",
            }
        ],
        today=datetime(2026, 5, 12, tzinfo=timezone.utc).date(),
    )

    assert lifecycle.state == "active"
    assert lifecycle.disposition_kind is None
    assert "next listing" in lifecycle.next_action


def test_case_lifecycle_affirmative_compromise_refines_disposed_status():
    lifecycle = build_case_lifecycle_signal(
        {"status": "COMPROMISED", "provider": "ecourts_india"},
        timeline=[
            {
                "event_date": "2026-05-12",
                "title": "Lok Adalat",
                "description": "Matter settled before Lok Adalat. Compromise recorded.",
            }
        ],
    )

    assert lifecycle.state == "disposed"
    assert lifecycle.disposition_kind == "compromised"


def test_case_lifecycle_disposed_with_reported_listing_keeps_prep_context():
    lifecycle = build_case_lifecycle_signal(
        {"status": "DISPOSED", "provider": "ecourts_india", "next_date": "2026-06-22"},
        timeline=[],
        obligations=[],
        today=datetime(2026, 5, 27, tzinfo=timezone.utc).date(),
    )

    assert lifecycle.state == "disposed"
    assert lifecycle.disposition_kind == "other"
    assert "still shows a listed date" in lifecycle.next_action
    assert "pending IA/application" in lifecycle.next_action


def test_case_lifecycle_disposed_with_old_reported_listing_does_not_say_prepare():
    lifecycle = build_case_lifecycle_signal(
        {"status": "DISPOSED", "provider": "ecourts_india", "next_date": "2024-06-20"},
        timeline=[],
        obligations=[],
        today=datetime(2026, 5, 27, tzinfo=timezone.utc).date(),
    )

    assert lifecycle.state == "disposed"
    assert lifecycle.disposition_kind == "other"
    assert "old listed date" in lifecycle.next_action
    assert "before treating the file as closed" in lifecycle.next_action
    assert "prepare for that listing" not in lifecycle.next_action.lower()


def test_case_lifecycle_part_heard_without_listing_is_critical():
    lifecycle = build_case_lifecycle_signal(
        {"status": "active", "court_stage": "PART HEARD", "provider": "ecourts_india"},
        timeline=[],
        obligations=[],
    )

    assert lifecycle.state == "active"
    assert lifecycle.urgency == "critical"
    assert "Part-heard matter has no next listing" in lifecycle.next_action
    assert "prepare continuation immediately" in lifecycle.next_action


def test_case_lifecycle_reserved_without_listing_tracks_pronouncement():
    lifecycle = build_case_lifecycle_signal(
        {
            "status": "active",
            "court_stage": "HEARD AND RESERVED",
            "provider": "ecourts_india",
        },
        timeline=[],
        obligations=[],
    )

    assert lifecycle.state == "active"
    assert lifecycle.urgency == "watch"
    assert "Judgment/order is reserved" in lifecycle.next_action
    assert "monitor pronouncement" in lifecycle.next_action


def test_case_lifecycle_sine_die_is_watch_state_without_disposal():
    lifecycle = build_case_lifecycle_signal(
        {
            "status": "active",
            "court_stage": "ADJOURNED SINE DIE",
            "provider": "ecourts_india",
        },
        timeline=[],
        obligations=[],
    )

    assert lifecycle.state == "active"
    assert lifecycle.disposition_kind is None
    assert lifecycle.urgency == "watch"
    assert "adjourned sine die" in lifecycle.next_action.lower()


def test_case_lifecycle_compliance_listing_is_critical():
    lifecycle = build_case_lifecycle_signal(
        {
            "status": "active",
            "current_purpose": "FOR COMPLIANCE",
            "next_date": "2026-06-22",
            "provider": "ecourts_india",
        },
        timeline=[],
        obligations=[],
    )

    assert lifecycle.state == "active"
    assert lifecycle.urgency == "critical"
    assert "Compliance listing on 2026-06-22" in lifecycle.next_action


def test_case_lifecycle_past_compliance_listing_requires_verification_not_date_prep():
    lifecycle = build_case_lifecycle_signal(
        {
            "status": "active",
            "current_purpose": "FOR COMPLIANCE",
            "next_date": "2026-05-07",
            "provider": "ecourts_india",
        },
        timeline=[],
        obligations=[],
        today=datetime(2026, 5, 27, tzinfo=timezone.utc).date(),
    )

    assert lifecycle.state == "active"
    assert lifecycle.urgency == "critical"
    assert "old compliance listed date" in lifecycle.next_action
    assert "before the date" not in lifecycle.next_action


def test_case_lifecycle_past_part_heard_listing_requires_verification_not_date_prep():
    lifecycle = build_case_lifecycle_signal(
        {
            "status": "active",
            "court_stage": "PART HEARD",
            "next_date": "2026-05-07",
            "provider": "ecourts_india",
        },
        timeline=[],
        obligations=[],
        today=datetime(2026, 5, 27, tzinfo=timezone.utc).date(),
    )

    assert lifecycle.state == "active"
    assert lifecycle.urgency == "critical"
    assert "old part-heard listed date" in lifecycle.next_action
    assert "Prepare continuation from the last argument" not in lifecycle.next_action


def test_case_lifecycle_exparte_event_is_critical_but_not_terminal():
    lifecycle = build_case_lifecycle_signal(
        {"status": "active", "provider": "ecourts_india", "next_date": "2026-06-22"},
        timeline=[
            {
                "event_date": "2026-02-03",
                "title": "EX-PARTE EVIDENCE",
                "description": "Defendant called absent. Hence defendant set exparte.",
            }
        ],
        obligations=[],
    )

    assert lifecycle.state == "active"
    assert lifecycle.disposition_kind is None
    assert lifecycle.event_date == "2026-02-03"
    assert lifecycle.urgency == "critical"
    assert "Ex-parte event recorded" in lifecycle.next_action


def test_case_lifecycle_exparte_set_aside_does_not_keep_emergency_flag():
    lifecycle = build_case_lifecycle_signal(
        {"status": "active", "provider": "ecourts_india", "next_date": "2026-06-22"},
        timeline=[
            {
                "event_date": "2026-02-03",
                "title": "EX-PARTE EVIDENCE",
                "description": "Defendant called absent. Hence defendant set exparte.",
            },
            {
                "event_date": "2026-03-01",
                "title": "Restored",
                "description": "Ex parte order set aside and matter restored.",
            },
        ],
        obligations=[],
    )

    assert lifecycle.state == "active"
    assert lifecycle.urgency == "normal"
    assert "next listing" in lifecycle.next_action


@pytest.mark.parametrize(
    ("title", "description", "expected_importance", "expected_reason"),
    [
        ("PART HEARD", "Arguments part heard.", "critical", "part_heard_continuation"),
        (
            "FOR COMPLIANCE",
            "Compliance affidavit to be filed.",
            "critical",
            "compliance_deadline",
        ),
        (
            "ORDERS RESERVED",
            "Heard and reserved for orders.",
            "important",
            "reserved_for_order_or_judgment",
        ),
        (
            "ADJOURNED SINE DIE",
            "Matter adjourned sine die.",
            "important",
            "sine_die_indefinite",
        ),
        (
            "CALL WITH IAS",
            "IA 12/2025 for counter of R1.",
            "important",
            "interlocutory_application",
        ),
        ("EX-PARTE EVIDENCE", "Defendant set exparte.", "critical", "ex_parte_event"),
    ],
)
def test_timeline_context_flags_practitioner_readiness_signals(
    title,
    description,
    expected_importance,
    expected_reason,
):
    signal = classify_timeline_context(
        title=title,
        description=description,
        has_order=False,
        has_business_text=True,
    )

    assert signal.importance.value == expected_importance
    assert expected_reason in signal.reasons


def test_ecourts_order_url_normalization_drops_unsupported_provider_urls():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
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
                {
                    "orderId": "evil",
                    "orderUrl": "https://evil.example/orders/source.pdf",
                },
            ],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["orders"][0].order_url == "https://webapi.ecourtsindia.com/orders/safe.pdf"
    assert result["orders"][1].order_url is None
    assert result["orders"][2].order_url is None


def test_ecourts_bare_order_url_is_filename_not_openable_pdf_url():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "APGU000054682016",
            "courtName": "District Court",
            "caseType": "Civil Suit",
            "petitioners": ["Alpha"],
            "respondents": ["Beta"],
            "judgmentOrders": [
                {
                    "orderId": "order-1",
                    "orderUrl": "order-1.pdf",
                    "orderDate": "2023-05-04",
                },
            ],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["orders"][0].filename == "order-1.pdf"
    assert result["orders"][0].order_url is None
    assert result["orders"][0].pdf_status == "pending"


def test_ecourts_timeline_merges_rich_business_with_compact_history():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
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
                    "business": (
                        "For hearing, at request of appellant counsel adjourned on payment of costs "
                        "of Rs.100/- payable to contesting respondents."
                    ),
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


def test_ecourts_order_dates_are_attached_to_matching_timeline_events():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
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
                    "businessOnDate": "2023-05-04",
                    "purposeOfListing": "ORDER",
                    "judge": "I Addl. District and Sessions Judge",
                }
            ],
            "judgmentOrders": [
                {
                    "orderId": "order-1",
                    "orderUrl": "order-1.pdf",
                    "orderDate": "2023-05-04",
                },
            ],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)
    event = result["timeline_events"][0]

    assert event.source_order_id == "order-1"
    assert event.source_order_ids == ["order-1"]
    assert event.importance == "normal"
    assert "order_available" in event.context_reasons


def test_ecourts_multiple_orders_on_same_date_attach_to_one_timeline_row():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "APHC010654082016",
            "courtName": "APHC",
            "caseType": "WP",
            "caseStatus": "DISPOSED",
            "petitioners": ["A"],
            "respondents": ["B"],
            "historyOfCaseHearings": [{"businessOnDate": "2024-04-24", "purposeOfListing": "JUDGMENT"}],
            "judgmentOrders": [
                {
                    "orderId": "order-1",
                    "orderUrl": "order-1.pdf",
                    "orderDate": "2024-04-24",
                },
                {
                    "orderId": "order-2",
                    "orderUrl": "order-2.pdf",
                    "orderDate": "2024-04-24",
                },
            ],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)
    event = result["timeline_events"][0]

    assert event.source_order_id == "order-1"
    assert event.source_order_ids == ["order-1", "order-2"]
    assert event.importance in {"important", "critical"}


def test_ecourts_order_only_payload_creates_timeline_events():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "DLHC010213652023",
            "courtName": "High Court of Delhi",
            "caseType": "Original Miscellaneous Petition",
            "caseStatus": "PENDING",
            "petitioners": ["Power Grid Corporation of India Limited"],
            "respondents": ["Ranjit Singh"],
            "interimOrders": [
                {
                    "orderUrl": "order-1.pdf",
                    "orderDate": "2024-01-08",
                    "description": "Interim Order",
                },
                {
                    "orderUrl": "order-2.pdf",
                    "orderDate": "2024-01-23",
                    "description": "Interim Order",
                },
            ],
            "files": {
                "files": [
                    {
                        "pdfFile": "DLHC010213652023-order-1.pdf",
                        "markdownContent": "# ORDER\\nDate: 2024-01-08",
                    },
                    {
                        "pdfFile": "DLHC010213652023-order-2.pdf",
                        "markdownContent": "# ORDER\\nDate: 2024-01-23",
                    },
                ]
            },
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert [event.event_date for event in result["timeline_events"]] == [
        "2024-01-08",
        "2024-01-23",
    ]
    assert [event.event_type for event in result["timeline_events"]] == [
        "court_order",
        "court_order",
    ]
    assert result["timeline_events"][0].source_order_ids == ["order-1.pdf"]
    assert result["timeline_events"][0].title == "Court order"
    assert result["timeline_events"][0].importance == "normal"
    assert result["orders"][0].filename == "order-1.pdf"
    assert result["orders"][0].text_available is True


def test_ecourts_supreme_court_order_text_dates_create_timeline_events():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "SCIN010457632018",
            "courtName": "Supreme Court of India",
            "caseType": "CA",
            "caseStatus": "PART_HEARD",
            "petitioners": ["Punjab State Power Corporation LTD"],
            "respondents": ["Sasan Power Limited"],
            "files": {
                "files": [
                    {
                        "pdfFile": "SCIN010457632018-order-1.pdf",
                        "markdownContent": (
                            "SUPREME COURT OF INDIA RECORD OF PROCEEDINGS\n"
                            "Date : 03-01-2019 These appeals were called on for hearing today.\n"
                            "O R D E R\nAppeals admitted."
                        ),
                    },
                    {
                        "pdfFile": "SCIN010457632018-order-2.pdf",
                        "markdownContent": (
                            "SUPREME COURT OF INDIA RECORD OF PROCEEDINGS\n"
                            "Date: 18-05-2022 This appeal was orally mentioned today.\n"
                            "Registry is directed to list the appeal."
                        ),
                    },
                ]
            },
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert [order.order_date for order in result["orders"]] == [
        "2019-01-03",
        "2022-05-18",
    ]
    assert [event.event_date for event in result["timeline_events"]] == [
        "2019-01-03",
        "2022-05-18",
    ]
    assert [event.event_type for event in result["timeline_events"]] == [
        "court_order",
        "court_order",
    ]
    assert result["timeline_events"][0].source_order_ids == ["order-1.pdf"]


def test_ecourts_order_date_text_fallback_does_not_use_inline_filing_date():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "SCIN010457632018",
            "courtName": "Supreme Court of India",
            "caseType": "CA",
            "caseStatus": "PART_HEARD",
            "petitioners": ["A"],
            "respondents": ["B"],
            "files": {
                "files": [
                    {
                        "pdfFile": "SCIN010457632018-order-1.pdf",
                        "markdownContent": (
                            "SUPREME COURT OF INDIA RECORD OF PROCEEDINGS\n"
                            "Filing Date: 15-03-2018\n"
                            "O R D E R\nList the appeals after pleadings are complete."
                        ),
                    }
                ]
            },
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["orders"][0].order_date is None
    assert result["timeline_events"] == []


def test_ecourts_order_date_without_hearing_row_is_not_lost():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "DLSW020513982019",
            "courtName": "District Court",
            "caseType": "Criminal Complaint Case",
            "caseStatus": "PENDING",
            "petitioners": ["A"],
            "respondents": ["B"],
            "historyOfCaseHearings": [
                {
                    "businessOnDate": "2025-12-08",
                    "hearingDate": "2026-03-16",
                    "purposeOfListing": "Arguments",
                }
            ],
            "interimOrders": [
                {"orderUrl": "order-22.pdf", "orderDate": "2025-12-08"},
                {"orderUrl": "order-23.pdf", "orderDate": "2026-01-09"},
            ],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    events_by_date = {event.event_date: event for event in result["timeline_events"]}
    assert events_by_date["2025-12-08"].source_order_ids == ["order-22.pdf"]
    assert events_by_date["2026-01-09"].event_type == "court_order"
    assert events_by_date["2026-01-09"].source_order_ids == ["order-23.pdf"]


def test_ecourts_timeline_context_flags_critical_generic_legal_markers():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "APGU000054682016",
            "courtName": "District Court",
            "caseType": "AS",
            "caseStatus": "PENDING",
            "petitioners": ["A"],
            "respondents": ["B"],
            "businessOnDateEntries": [
                {
                    "businessOnDate": "2020-03-02",
                    "business": (
                        "Counsel for appellant filed memo stating that appellant died on 23-01-2020. "
                        "For steps, call on 16-04-2020."
                    ),
                }
            ],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)
    event = result["timeline_events"][0]

    assert event.importance == "critical"
    assert "party_death_or_substitution" in event.context_reasons
    assert "next_step_required" in event.context_reasons


def test_ecourts_rate_limit_maps_to_safe_provider_error():
    adapter = _raw_ecourts_adapter(LegalVerticalSettings(ecourts_india_api_token="token"))
    response = httpx.Response(429, headers={"Retry-After": "12"}, json={"error": "slow down"})

    with pytest.raises(LegalProviderError) as exc_info:
        adapter._json_or_error(response, request_id="test-request", method="GET")

    assert exc_info.value.code == "LEGAL_PROVIDER_RATE_LIMITED"
    assert exc_info.value.retry_after_seconds == 12
    assert "slow down" not in exc_info.value.message


def test_ecourts_server_error_maps_to_provider_unavailable():
    adapter = _raw_ecourts_adapter(LegalVerticalSettings(ecourts_india_api_token="token"))
    response = httpx.Response(503, json={"error": "maintenance"})

    with pytest.raises(LegalProviderError) as exc_info:
        adapter._json_or_error(response, request_id="test-request", method="GET")

    assert exc_info.value.code == "LEGAL_PROVIDER_UNAVAILABLE"
    assert exc_info.value.status_code == 502
    assert "maintenance" not in exc_info.value.message


def test_ecourts_empty_case_detail_maps_to_not_found():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    with pytest.raises(LegalProviderError) as exc_info:
        adapter._normalize_case_detail(
            {"data": {"message": "No record found"}},
            request_kind="case_by_cnr",
            include_raw=False,
        )

    assert exc_info.value.code == "LEGAL_PROVIDER_NOT_FOUND"


def test_ecourts_refresh_request_snapshot_preserves_ack_payload():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {"message": "refresh queued", "retryAfterSeconds": 12},
        "meta": {"requestId": "req_refresh"},
    }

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
    adapter = _raw_ecourts_adapter(LegalVerticalSettings(ecourts_india_api_token="token"))
    response = httpx.Response(200, json=[{"state": "Andhra Pradesh"}])

    payload = adapter._json_or_error(response, request_id="test-request", method="GET")

    assert payload == [{"state": "Andhra Pradesh"}]


@pytest.mark.asyncio
async def test_ecourts_court_structure_uses_partner_endpoint_and_auth(monkeypatch):
    adapter = _raw_ecourts_adapter(LegalVerticalSettings(ecourts_india_api_token="token"))
    calls: list[dict] = []

    async def fake_get(path, *, request_id, params=None, auth_required=True):
        calls.append(
            {
                "path": path,
                "request_id": request_id,
                "params": params,
                "auth_required": auth_required,
            }
        )
        return [{"state": "DL", "stateName": "Delhi"}]

    monkeypatch.setattr(adapter, "_get", fake_get)

    payload = await adapter.fetch_court_structure_raw(request_id="req-court-structure")

    assert payload == [{"state": "DL", "stateName": "Delhi"}]
    assert calls == [
        {
            "path": "/api/partner/causelist/court-structure/states",
            "request_id": "req-court-structure",
            "params": None,
            "auth_required": True,
        }
    ]
