from datetime import datetime, timezone

import httpx
import pytest

import services.verticals.legal.providers.ecourts_india.provider as ecourts_provider_module
from adapters.verticals.legal.ecourts_india import (
    EcourtsIndiaCourtDataAdapter as RawEcourtsIndiaCourtDataAdapter,
)
from models.verticals.legal import (
    LegalMatterImportDraft,
    LegalProviderSource,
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
from services.verticals.legal.sync_service import LegalMatterSyncService


def _ecourts_provider(
    settings: LegalVerticalSettings,
) -> EcourtsIndiaCourtDataProvider:
    """Build the Legal-owned provider used by normalization tests."""
    return EcourtsIndiaCourtDataProvider(RawEcourtsIndiaCourtDataAdapter(settings))


def _raw_ecourts_adapter(settings: LegalVerticalSettings):
    """Build the thin raw HTTP adapter for transport-only tests."""
    return RawEcourtsIndiaCourtDataAdapter(settings)


def test_ecourts_case_detail_normalizes_sparse_payload_without_crashing():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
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


def test_ecourts_normalizes_source_linked_evidence_families():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "courtCaseData": {
                "cnr": "DLND020047882015",
                "cnrCourtCode": "DLND",
                "cnrCaseNumber": "004788",
                "cnrYear": "2015",
                "caseNumber": "CC/24807/2016",
                "internalCaseNo": "24807",
                "district": "New Delhi",
                "state": "DL",
                "stateCode": "26",
                "districtCode": "7",
                "courtCode": "DLND02",
                "courtName": "Chief Metropolitan Magistrate, New Delhi, PHC",
                "courtNo": 2,
                "caseType": "CC",
                "caseTypeSub": "Criminal Procedure Code.",
                "caseStatus": "PENDING",
                "filingDate": "21-12-2015",
                "registrationDate": "2015-12-21",
                "firstHearingDate": "2016-01-05",
                "nextHearingDate": "2018-07-07",
                "filingToFirstHearingDays": 15,
                "caseCategoryFacetPath": "Criminal Law/Other Criminal Matters",
                "iaCount": 1,
                "hearingCount": 1,
                "orderCount": 1,
                "petitioners": ["State"],
                "petitionerAdvocates": ["APP"],
                "respondents": ["Accused A"],
                "respondentAdvocates": ["Defence Counsel"],
                "acts": ["u/s 138 Negotiable Instruments Act"],
                "firDetails": {
                    "firNumber": "123/2024",
                    "policeStation": "Connaught Place",
                    "sections": ["420 IPC"],
                },
                "historyOfCaseHearings": [
                    {
                        "businessOnDate": "2016-01-05",
                        "hearingDate": "2016-04-07",
                        "purposeOfListing": "Misc./ Appearance",
                    }
                ],
                "businessOnDateEntries": [
                    {
                        "businessOnDate": "2016-01-05",
                        "business": ("Accused absent. File reply within 2 weeks. " "Costs of Rs.1000 imposed."),
                    }
                ],
                "interlocutoryApplications": [
                    {
                        "regNo": "IA/1/2025",
                        "particular": "Application for exemption from personal appearance",
                        "filedBy": "Respondent",
                        "filingDate": "2025-01-02",
                        "filingNo": "IAF/10/2025",
                        "registrationDate": "2025-01-03",
                        "status": "Pending",
                        "respondent": "Accused A",
                        "actionType": "For counter",
                        "benchLocation": "New Delhi",
                    }
                ],
                "processes": [
                    {
                        "processId": "PROC-1",
                        "processDate": "2025-01-03",
                        "processTitle": "Summons to accused",
                        "status": "Issued",
                    }
                ],
                "notices": [{"noticeId": "N-1", "status": "Served"}],
                "filedDocuments": [{"documentName": "Vakalatnama", "status": "Filed"}],
                "linkCases": [{"caseNumber": "CC/1/2016"}],
                "taggedMatters": [{"caseNumber": "CC/2/2016"}],
                "earlierCourtDetails": [
                    {
                        "courtName": "Trial Court",
                        "caseNumber": "TC/1/2015",
                        "decisionDate": "2015-12-20",
                    }
                ],
                "subordinateCourt": {
                    "courtName": "Lower Court",
                    "caseNumber": "LC/1/2014",
                },
                "listingDates": [{"date": "2018-07-07", "listingNo": 14}],
                "caveatDetails": [{"caveatNo": "CAV/1/2025"}],
                "judgmentOrders": [
                    {
                        "orderDate": "2018-07-07",
                        "orderType": "COPY OF ORDER",
                        "orderUrl": "order-1.pdf",
                    }
                ],
            },
            "entityInfo": {"dateModified": "2026-05-01T09:38:35.670942Z"},
            "files": {
                "files": [
                    {
                        "pdfFile": "DLND020047882015-order-1.pdf",
                        "markdownContent": "Order text with compensation direction.",
                        "aiAnalysis": {"summary": "Provider summary"},
                    }
                ]
            },
            "descriptions": {
                "enumLookup": {
                    "caseType": {"CC": "Criminal Complaint Case"},
                    "courtCode": {"DLND02": "Chief Metropolitan Magistrate, New Delhi, PHC"},
                    "stateCode": {"26": "Delhi"},
                }
            },
            "caseAiAnalysis": {"summary": "Provider case summary"},
        },
        "meta": {"requestId": "req_123"},
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=True)
    normalized = result["snapshot"].normalized_payload

    assert result["matter"].case_type_full == "Criminal Procedure Code."
    assert result["matter"].filing_to_first_hearing_days == 15
    assert result["court_context"]["court_code_label"].startswith("Chief")
    assert any(item["identifier_type"] == "internal_case_number" for item in result["alternate_identifiers"])
    assert result["legal_provisions"][0]["raw_text"] == ("u/s 138 Negotiable Instruments Act")
    assert result["legal_provisions"][0]["provision_family"] == "special_statute"
    assert {party["side"] for party in result["parties"]} == {
        "petitioner",
        "respondent",
    }
    assert result["applications"][0]["classification"] == "exemption"
    assert result["applications"][0]["filing_number"] == "IAF/10/2025"
    assert result["applications"][0]["registration_date"] == "2025-01-03"
    assert result["applications"][0]["respondent"] == "Accused A"
    assert result["applications"][0]["action_type"] == "For counter"
    assert result["applications"][0]["bench_location"] == "New Delhi"
    assert result["process_events"][0]["service_outcome"] == "issued"
    assert result["criminal_context"]["record"]["firNumber"] == "123/2024"
    assert len(result["connected_matters"]) == 2
    assert len(result["lower_court_context"]) == 2
    assert result["lower_court_context"][1]["source_ref"] == ("courtCaseData.subordinateCourt")
    assert result["caveats"][0]["record"]["caveatNo"] == "CAV/1/2025"
    assert result["cause_list_entries"][0]["listing_no"] == "14"
    assert result["provider_analysis"]["count"] == 2
    assert result["provider_analysis"]["items"][0]["trust_state"] == ("provider_ai_needs_review")
    assert any(signal["signal_kind"] == "deadline_language" for signal in result["procedural_signals"])
    assert any(hint["hint_kind"] == "costs" for hint in result["monetary_direction_hints"])
    assert result["quality"]["source_coverage"]["applications"] == 1
    assert any(
        check["check_id"] == "ia_count_consistent" and check["status"] == "pass"
        for check in result["quality"]["checks"]
    )
    source_index = result["source_index"]
    application_source_ref = result["applications"][0]["source_ref"]
    order_source = result["orders"][0]
    timeline_source = result["timeline_events"][0]

    assert source_index["matter:cnr_number"]["raw_path"] == ("$.data.courtCaseData.cnr")
    assert source_index["matter:cnr_number"]["raw_value_excerpt"] == ("DLND020047882015")
    assert result["applications"][0]["source_refs"] == [application_source_ref]
    assert source_index[application_source_ref]["raw_path"] == ("$.data.courtCaseData.interlocutoryApplications[0]")
    assert source_index[result["lower_court_context"][1]["source_ref"]]["raw_path"] == (
        "$.data.courtCaseData.subordinateCourt"
    )
    assert timeline_source.source_raw_path == ("$.data.courtCaseData.businessOnDateEntries[0]")
    assert source_index[timeline_source.source_ref]["raw_value_excerpt"].startswith("Accused absent.")
    assert "$.data.courtCaseData.judgmentOrders[0]" in order_source.source_raw_paths
    assert "$.data.files.files[0]" in order_source.source_raw_paths
    assert source_index[order_source.source_ref]["raw_paths"] == (order_source.source_raw_paths)
    second_result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=True)
    assert second_result["snapshot"].request_hash == result["snapshot"].request_hash

    assert "applications" in normalized
    assert "quality" in normalized
    assert "source_index" in normalized
    assert normalized["source_index"]["matter:cnr_number"] == (source_index["matter:cnr_number"])
    assert normalized["provider_transport"]["request_id"] == "req_123"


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
async def test_ecourts_refresh_case_fetches_detail_after_async_ack(monkeypatch):
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    calls: list[tuple[str, str | int]] = []

    async def fake_sleep(seconds: int):
        calls.append(("sleep", seconds))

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
                    "estimatedTime": "5-10 minutes",
                },
                "meta": {"request_id": request_id},
            }
        return {
            "data": {
                "courtCaseData": {
                    "cnr": "APGU1E0015662025",
                    "caseStatus": "PENDING",
                    "stageOfCase": "UNKNOWN",
                    "stageOfCaseRaw": "CALL WITH IAS",
                    "purpose": "CALL WITH IAS",
                    "lastHearingDate": "2026-05-11",
                    "courtName": "PRL. JUNIOR CIVIL JUDGE COURT",
                    "caseType": "OS",
                    "caseNumber": "201700004592025",
                    "petitioners": ["Jyothula Muralikrishna"],
                    "respondents": ["Shaik Salam"],
                    "nextHearingDate": "2026-06-22",
                    "businessOnDateEntries": [
                        {
                            "date": "2026-05-11",
                            "courtOf": "PRL. JR. CIVIL JUDGE",
                            "business": "IA pending call on 22-06-2026.",
                            "nextPurpose": "CALL WITH IAS",
                            "nextHearingDate": "2026-06-22",
                        }
                    ],
                },
                "entityInfo": {
                    "dateModified": "2026-05-14T00:09:52.690362Z",
                },
            },
            "meta": {"request_id": request_id},
        }

    monkeypatch.setattr(ecourts_provider_module.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(adapter._client, "_request", fake_request)

    result = await adapter.refresh_case(
        "APGU1E0015662025",
        request_id="test-refresh",
        include_raw=True,
    )

    assert calls[:3] == [
        ("POST", "/api/partner/case/APGU1E0015662025/refresh"),
        ("sleep", 10),
        ("GET", "/api/partner/case/APGU1E0015662025"),
    ]
    assert result["snapshot"].request_kind == "case_refresh"
    assert result["matter"].stage == "CALL WITH IAS"
    assert result["matter"].current_purpose == "CALL WITH IAS"
    assert result["matter"].last_hearing_date == "2026-05-11"
    assert result["matter"].last_business_text == "IA pending call on 22-06-2026."
    assert result["matter"].provider_data_modified_at.isoformat().startswith("2026-05-14T00:09:52")
    assert result["matter"].next_date == "2026-06-22"
    assert result["timeline_events"][0].next_hearing_date == "2026-06-22"
    assert result["timeline_events"][0].business_text == "IA pending call on 22-06-2026."
    assert result["timeline_events"][0].court_officer == "PRL. JR. CIVIL JUDGE"
    assert "IA pending call" in result["timeline_events"][0].description


@pytest.mark.asyncio
async def test_ecourts_request_case_refresh_returns_ready_detail_when_post_includes_case(monkeypatch):
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    calls: list[tuple[str, str | int]] = []

    async def fake_request(
        method: str,
        path: str,
        *,
        request_id: str,
        params: dict | None = None,
        auth_required: bool = True,
    ):
        del params, auth_required
        calls.append((method, path))
        return {
            "data": {
                "courtCaseData": {
                    "cnr": "APGU1E0015662025",
                    "caseStatus": "PENDING",
                    "stageOfCaseRaw": "CALL WITH IAS",
                    "purpose": "CALL WITH IAS",
                    "courtName": "PRL. JUNIOR CIVIL JUDGE COURT",
                    "caseType": "OS",
                    "caseNumber": "201700004592025",
                    "petitioners": ["Jyothula Muralikrishna"],
                    "respondents": ["Shaik Salam"],
                    "nextHearingDate": "2026-06-22",
                }
            },
            "meta": {"request_id": request_id},
        }

    monkeypatch.setattr(adapter._client, "_request", fake_request)

    result = await adapter.request_case_refresh(
        "APGU1E0015662025",
        request_id="test-refresh",
        include_raw=True,
    )

    assert calls == [("POST", "/api/partner/case/APGU1E0015662025/refresh")]
    assert result["refresh_status"] == "refreshed_case_detail"
    assert result["snapshot"].request_kind == "case_refresh"
    assert result["matter"].cnr_number == "APGU1E0015662025"
    assert result["matter"].next_date == "2026-06-22"


@pytest.mark.asyncio
async def test_ecourts_refresh_case_detail_returns_pending_when_detail_not_ready(
    monkeypatch,
):
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    adapter.REFRESH_POLL_ATTEMPTS = 2
    calls: list[tuple[str, str | int]] = []

    async def fake_sleep(seconds: int):
        calls.append(("sleep", seconds))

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
        return {
            "data": {"message": "The court record was not found"},
            "meta": {"request_id": request_id},
        }

    monkeypatch.setattr(ecourts_provider_module.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(adapter._client, "_request", fake_request)

    result = await adapter.refresh_case_detail(
        "APGU1E0015662025",
        request_id="test-refresh",
        include_raw=True,
    )

    assert calls == [
        ("POST", "/api/partner/case/APGU1E0015662025/refresh"),
        ("sleep", 10),
        ("GET", "/api/partner/case/APGU1E0015662025"),
        ("sleep", 10),
        ("GET", "/api/partner/case/APGU1E0015662025"),
    ]
    assert result["status"] == "not_found_after_refresh"
    assert result["snapshot"].request_kind == "case_refresh_request"
    assert result["warnings"][0].code == "LEGAL_PROVIDER_NOT_FOUND"
    assert "matter" not in result


def test_ecourts_stage_prefers_specific_non_garbage_value():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    unknown_stage = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "APGU1E0015662025",
                    "caseStatus": "PENDING",
                    "courtName": "PRL. JUNIOR CIVIL JUDGE COURT",
                    "caseType": "OS",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "stageOfCase": "UNKNOWN",
                    "stageOfCaseRaw": "CALL WITH IAS",
                    "purpose": "CALL WITH IAS",
                    "nextHearingDate": "2026-06-22",
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=False,
    )
    real_stage = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "DLHC010001232024",
                    "caseStatus": "PENDING",
                    "courtName": "Delhi High Court",
                    "caseType": "Writ Petition",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "stageOfCase": "For Arguments",
                    "stageOfCaseRaw": "ARG",
                    "purpose": "ARG",
                    "nextHearingDate": "2026-06-22",
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=False,
    )

    assert unknown_stage["matter"].stage == "CALL WITH IAS"
    assert real_stage["matter"].stage == "For Arguments"


def test_ecourts_stage_skips_separator_only_provider_values():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "HCMA011752952024",
                    "caseStatus": "DISPOSED",
                    "courtName": "Madras High Court",
                    "caseType": "WA",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "stageOfCase": "==============================",
                    "stageOfCaseRaw": "FOR REPORTING COMPLIANCE",
                    "purpose": "==============================",
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=False,
    )

    assert result["matter"].stage == "FOR REPORTING COMPLIANCE"
    assert result["matter"].current_purpose == "FOR REPORTING COMPLIANCE"


def test_ecourts_generic_value_detection_preserves_legal_identifiers():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    assert adapter._normalizer._is_generic_court_value("==============================") is True
    assert adapter._normalizer._is_generic_court_value("N.A.") is True
    assert adapter._normalizer._is_generic_court_value("IA-1/2025") is False
    assert adapter._normalizer._is_generic_court_value("O.S. 459/2025") is False
    assert adapter._normalizer._is_generic_court_value("FOR REPORTING COMPLIANCE") is False


def test_ecourts_court_name_prefers_enum_label_over_short_provider_code():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "HCMA011752952024",
                    "caseStatus": "DISPOSED",
                    "courtName": "HCHC",
                    "cnrCourtCode": "HCMA01",
                    "caseType": "CA",
                    "petitioners": ["Thyro Laboratories"],
                    "respondents": ["Thyrocare Technologies LTD"],
                },
                "descriptions": {
                    "enumLookup": {
                        "courtCode": {
                            "HCMA01": "Madras High Court, Chennai, Tamil Nadu",
                        }
                    }
                },
            }
        },
        request_kind="case_by_cnr",
        include_raw=False,
    )

    assert result["matter"].court_name == "Madras High Court, Chennai, Tamil Nadu"


def test_ecourts_preserves_proceeding_status_as_stage_when_stage_missing():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "DLHC010001232024",
                    "caseStatus": "HEARD AND RESERVED",
                    "courtName": "Delhi High Court",
                    "caseType": "Writ Petition",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=False,
    )

    assert result["matter"].status == "HEARD AND RESERVED"
    assert result["matter"].stage == "HEARD AND RESERVED"
    assert result["matter"].current_purpose == "HEARD AND RESERVED"


def test_ecourts_derives_current_purpose_from_latest_hearing_history_when_top_level_missing():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "NCLTDL0089582019",
                    "caseStatus": "PENDING",
                    "courtName": "NCLT New Delhi",
                    "caseType": "Company Petition",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "nextHearingDate": "2026-05-07",
                    "historyOfCaseHearings": [
                        {
                            "businessOnDate": "2026-01-20",
                            "hearingDate": "2026-03-25",
                            "purposeOfListing": "For Directions",
                        },
                        {
                            "businessOnDate": "2026-03-25",
                            "hearingDate": "2026-05-07",
                            "purposeOfListing": "Arguments",
                        },
                    ],
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=True,
    )

    assert result["matter"].status == "PENDING"
    assert result["matter"].stage == "Arguments"
    assert result["matter"].current_purpose == "Arguments"
    assert result["matter"].last_hearing_date == "2026-03-25"
    source_index = result["source_index"]
    assert source_index["matter:stage"]["raw_path"] == (
        "$.data.courtCaseData.historyOfCaseHearings[1].purposeOfListing"
    )
    assert source_index["matter:current_purpose"]["raw_path"] == (
        "$.data.courtCaseData.historyOfCaseHearings[1].purposeOfListing"
    )
    assert source_index["matter:last_hearing_date"]["raw_path"] == (
        "$.data.courtCaseData.historyOfCaseHearings[1].businessOnDate"
    )


def test_ecourts_does_not_promote_future_listing_to_last_completed_hearing():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "DLHC010147692025",
                    "caseStatus": "PENDING",
                    "courtName": "High Court of Delhi",
                    "caseType": "CS",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "stageOfCaseRaw": "FRESH MATTERS and IAS",
                    "purpose": "FRESH MATTERS and IAS",
                    "nextHearingDate": "2099-09-15",
                    "lastHearingDate": "2099-09-15",
                    "interimOrders": [
                        {
                            "orderDate": "2099-05-11",
                            "description": "View ORDER",
                            "orderUrl": "order-1.pdf",
                        }
                    ],
                },
                "entityInfo": {"lastDateOfHearing": "2025-03-21T00:00:00Z"},
            }
        },
        request_kind="import_cnr_preview",
        include_raw=True,
    )

    assert result["matter"].next_date == "2099-09-15"
    assert result["matter"].last_hearing_date is None
    assert "matter:last_hearing_date" not in result["source_index"]
    assert any(
        warning["check_id"] == "future_last_hearing_date"
        for warning in result["snapshot"].normalized_payload["quality"]["warnings"]
    )


def test_ecourts_falls_back_to_hearing_history_when_raw_last_hearing_is_future_listing():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "APGU1E0015662025",
                    "caseStatus": "PENDING",
                    "courtName": "Prl. Junior Civil Judge Court",
                    "caseType": "OS",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "stageOfCaseRaw": "CALL WITH IAS",
                    "purpose": "CALL WITH IAS",
                    "nextHearingDate": "2099-06-22",
                    "lastHearingDate": "2099-06-22",
                    "historyOfCaseHearings": [
                        {
                            "businessOnDate": "2026-05-11",
                            "hearingDate": "2099-06-22",
                            "purposeOfListing": "CALL WITH IAS",
                        }
                    ],
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=True,
    )

    assert result["matter"].last_hearing_date == "2026-05-11"
    assert result["source_index"]["matter:last_hearing_date"]["raw_path"] == (
        "$.data.courtCaseData.historyOfCaseHearings[0].businessOnDate"
    )


def test_ecourts_treats_last_hearing_equal_to_listing_as_ambiguous_without_hearing_history():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "DLHC010133842019",
                    "caseStatus": "PENDING",
                    "courtName": "High Court of Delhi",
                    "caseType": "CS",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "nextHearingDate": "2025-05-02",
                    "lastHearingDate": "2025-05-02",
                    "interimOrders": [{"orderDate": "2025-05-02", "description": "View ORDER"}],
                }
            }
        },
        request_kind="import_cnr_preview",
        include_raw=True,
    )

    assert result["matter"].last_hearing_date is None
    assert "matter:last_hearing_date" not in result["source_index"]
    assert any(
        warning["check_id"] == "ambiguous_last_hearing_equals_listing"
        for warning in result["snapshot"].normalized_payload["quality"]["warnings"]
    )


def test_ecourts_suppresses_next_date_that_predates_latest_completed_hearing():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "MPHC010000022024",
                    "caseStatus": "PENDING",
                    "courtName": "High Court of Madhya Pradesh",
                    "caseType": "WP",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "nextHearingDate": "2020-01-08",
                    "lastHearingDate": "2020-11-27",
                    "historyOfCaseHearings": [
                        {
                            "businessOnDate": "2020-07-23",
                            "hearingDate": "2020-10-24",
                            "purposeOfListing": "[SERVICE/COMPLIANCE]-BEFORE REGISTRAR(J)",
                        }
                    ],
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=True,
    )

    assert result["matter"].last_hearing_date == "2020-11-27"
    assert result["matter"].next_date is None
    assert "matter:next_date" not in result["source_index"]
    assert any(
        warning["check_id"] == "stale_next_date_before_latest_hearing"
        for warning in result["snapshot"].normalized_payload["quality"]["warnings"]
    )


def test_ecourts_falls_back_to_latest_hearing_row_next_date_when_top_level_next_is_stale():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "APGU1E0015662025",
                    "caseStatus": "PENDING",
                    "courtName": "Prl. Junior Civil Judge Court",
                    "caseType": "OS",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "nextHearingDate": "2020-01-08",
                    "historyOfCaseHearings": [
                        {
                            "businessOnDate": "2020-05-11",
                            "hearingDate": "2099-06-22",
                            "purposeOfListing": "CALL WITH IAS",
                        }
                    ],
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=True,
    )

    assert result["matter"].last_hearing_date == "2020-05-11"
    assert result["matter"].next_date == "2099-06-22"
    assert result["source_index"]["matter:next_date"]["raw_path"] == (
        "$.data.courtCaseData.historyOfCaseHearings[0].hearingDate"
    )
    assert any(
        warning["check_id"] == "stale_next_date_before_latest_hearing"
        for warning in result["snapshot"].normalized_payload["quality"]["warnings"]
    )


def test_ecourts_keeps_past_provider_listing_when_it_is_after_last_completed_hearing():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "NCLTDL0089582019",
                    "caseStatus": "PENDING",
                    "courtName": "NCLT Delhi",
                    "caseType": "CP IB",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "lastHearingDate": "2020-03-25",
                    "nextHearingDate": "2020-05-07",
                    "historyOfCaseHearings": [
                        {
                            "businessOnDate": "2020-03-25",
                            "hearingDate": "2020-05-07",
                            "purposeOfListing": "Arguments",
                        }
                    ],
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=True,
    )

    assert result["matter"].last_hearing_date == "2020-03-25"
    assert result["matter"].next_date == "2020-05-07"
    assert not any(
        warning["check_id"] == "stale_next_date_before_latest_hearing"
        for warning in result["snapshot"].normalized_payload["quality"]["warnings"]
    )


def test_ecourts_does_not_treat_disposal_date_as_next_listing():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "DLND020047882015",
                    "caseStatus": "DISPOSED",
                    "courtName": "Chief Metropolitan Magistrate",
                    "caseType": "CC",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "decisionDate": "2018-07-07",
                    "lastHearingDate": "2018-07-07",
                    "nextHearingDate": "2018-07-07",
                    "historyOfCaseHearings": [
                        {
                            "businessOnDate": "2018-07-07",
                            "purposeOfListing": "Disposed",
                        }
                    ],
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=True,
    )

    assert result["matter"].status == "DISPOSED"
    assert result["matter"].decision_date == "2018-07-07"
    assert result["matter"].last_hearing_date == "2018-07-07"
    assert result["matter"].next_date is None
    assert "matter:next_date" not in result["source_index"]
    assert any(
        warning["check_id"] == "terminal_next_date_not_listing"
        for warning in result["snapshot"].normalized_payload["quality"]["warnings"]
    )
    assert not any(
        warning["check_id"] == "stale_next_date_before_latest_hearing"
        for warning in result["snapshot"].normalized_payload["quality"]["warnings"]
    )


def test_ecourts_latest_business_uses_parsed_dates_not_string_order():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "APGU170000142019",
                    "caseStatus": "PENDING",
                    "courtName": "Prl. Civil Judge",
                    "caseType": "OS",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "businessOnDateEntries": [
                        {
                            "date": "14-04-2026",
                            "business": "Older April business.",
                            "nextPurpose": "CALL",
                        },
                        {
                            "date": "02-05-2026",
                            "business": "Later May business.",
                            "nextPurpose": "CALL",
                        },
                    ],
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=False,
    )

    assert result["matter"].last_business_text == "Later May business."


def test_ecourts_uses_richer_tribunal_case_data_without_losing_provenance():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))

    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "NCLTKC0007392023",
                    "state": "N/A",
                    "caseType": "CP_IBC",
                    "caseStatus": "PENDING",
                    "petitioners": ["JM Financial ARC"],
                    "respondents": ["KG Paul"],
                    "nextHearingDate": "2024-04-19",
                    "historyOfCaseHearings": [
                        {
                            "businessOnDate": "2024-04-18",
                            "hearingDate": "2024-04-19",
                            "purposeOfListing": "Admission",
                        }
                    ],
                },
                "tribunalCaseData": {
                    "cnr": "NCLTKC0007392023",
                    "state": "KL",
                    "district": "Kochi",
                    "courtName": "NCLT Kochi",
                    "caseType": "CP_IBC",
                    "caseTypeRaw": "Company Petition IB (IBC)",
                    "caseStatus": "PENDING",
                    "petitioners": ["JM Financial ARC"],
                    "respondents": ["KG Paul"],
                    "petitionerAdvocates": ["NA"],
                    "respondentAdvocates": ["Not Available"],
                    "nextHearingDate": "2024-04-19",
                    "lastHearingDate": "2024-04-18",
                    "hearingCount": 2,
                    "interimOrderCount": 2,
                    "judgmentCount": 1,
                    "historyOfCaseHearings": [
                        {
                            "businessOnDate": "2024-01-17",
                            "hearingDate": "2024-02-22",
                            "purposeOfListing": "Admission",
                            "actionTaken": "Hearing",
                            "nextPurpose": "Hearing",
                        },
                        {
                            "businessOnDate": "2024-04-18",
                            "hearingDate": "2024-04-19",
                            "purposeOfListing": "Admission",
                            "actionTaken": "Admitted",
                            "nextPurpose": "Report Submission",
                        },
                    ],
                    "interimOrders": [
                        {"orderDate": "2024-01-17", "description": "Interim Order"},
                        {"orderDate": "2024-04-18", "description": "Interim Order"},
                    ],
                    "interlocutoryApplications": [
                        {
                            "regNo": "IA(I.B.C)/277/KOB/2024",
                            "particular": "Interlocutory Application (I.B.C)",
                            "filingNo": "3214117005842024",
                            "status": "Pending",
                        }
                    ],
                    "ncltPartyDetails": {
                        "P1": {
                            "partyName": "JM Financial ARC",
                            "partyType": "P1",
                            "email": "petitioner@example.test",
                            "mobile": "+919999999999",
                            "advocates": [{"name": "Counsel P", "mobile": "+918888888888"}],
                        },
                        "R1": {
                            "partyName": "KG Paul",
                            "partyType": "R1",
                            "advocateName": "Counsel R",
                        },
                    },
                    "ncltParentCase": {
                        "caseNo": "CP(IB)/1/KOB/2023",
                        "filingNo": "3214117001112023",
                        "caseType": "CP_IBC",
                    },
                    "ncltAppealMapping": [
                        {
                            "caseNo": "CA(AT)(Ins) 10/2024",
                            "filingNo": "3214117002222024",
                            "caseType": "Appeal",
                        }
                    ],
                    "ncltDefectFree": "YES</br>22-05-2019",
                    "ncltPendingAtScrutiny": "NO",
                    "ncltRefiled": "YES",
                    "ncltRefiledDate": "2024-03-01",
                },
                "descriptions": {
                    "enumLookup": {
                        "caseType": {"CP_IBC": "Company Petition (IBC)"},
                        "courtCode": {"NCLTKC0": "NCLT - National Company Law Tribunal, Kochi Bench"},
                    }
                },
            }
        },
        request_kind="import_cnr_preview",
        include_raw=True,
    )

    matter = result["matter"]
    assert matter.court_type == "nclt"
    assert matter.state == "KL"
    assert matter.district == "Kochi"
    assert matter.case_type_full == "Company Petition (IBC)"
    assert matter.stage == "Report Submission"
    assert matter.current_purpose == "Report Submission"
    assert matter.advocates == []
    assert matter.respondent_advocates == []
    assert matter.last_hearing_date == "2024-04-18"
    assert matter.hearing_count == 2
    assert matter.order_count == 3
    assert len(result["timeline_events"]) == 2
    assert len(result["orders"]) == 2
    assert result["applications"][0]["filing_number"] == "3214117005842024"
    assert result["applications"][0]["source_raw_path"] == (
        "$.data.tribunalCaseData.interlocutoryApplications[0]"
    )
    top_level_petitioner = next(
        item
        for item in result["parties"]
        if item.get("source_party_key") == "petitioners" and item.get("side") == "petitioner"
    )
    assert top_level_petitioner["advocates"] == []
    nclt_petitioner = next(
        item
        for item in result["parties"]
        if item.get("source_party_key") == "ncltPartyDetails" and item.get("side") == "petitioner"
    )
    assert nclt_petitioner["name"] == "JM Financial ARC"
    assert nclt_petitioner["advocates"] == ["Counsel P"]
    assert "email" not in nclt_petitioner
    assert "mobile" not in nclt_petitioner
    registry_status = {
        item["registry_status_type"]: item
        for item in result["registry_status"]
    }
    assert registry_status["defect_free_reported"]["value"] == "YES</br>22-05-2019"
    assert registry_status["defect_free_reported"]["status_date"] == "22-05-2019"
    assert registry_status["refiled_date"]["status_date"] == "2024-03-01"
    connected_relationships = {
        item["relationship"]: item
        for item in result["connected_matters"]
    }
    assert connected_relationships["parent"]["case_number"] == "CP(IB)/1/KOB/2023"
    assert connected_relationships["parent"]["filing_number"] == "3214117001112023"
    assert connected_relationships["appeal_mapping"]["case_number"] == "CA(AT)(Ins) 10/2024"
    source_index = result["source_index"]
    assert source_index["matter:stage"]["raw_path"] == (
        "$.data.tribunalCaseData.historyOfCaseHearings[1].nextPurpose"
    )
    assert source_index["matter:hearing_count"]["raw_path"] == "$.data.tribunalCaseData.hearingCount"
    assert source_index["tribunalCaseData.ncltPartyDetails.P1"]["raw_path"] == (
        "$.data.tribunalCaseData.ncltPartyDetails.P1"
    )
    assert "petitioner@example.test" not in source_index["tribunalCaseData.ncltPartyDetails.P1"][
        "raw_value_excerpt"
    ]
    assert "+919999999999" not in source_index["tribunalCaseData.ncltPartyDetails.P1"]["raw_value_excerpt"]
    assert source_index["tribunalCaseData.ncltParentCase"]["raw_path"] == (
        "$.data.tribunalCaseData.ncltParentCase"
    )
    assert result["timeline_events"][1].source_raw_path == (
        "$.data.tribunalCaseData.historyOfCaseHearings[1]"
    )


def test_ecourts_preserves_explicit_zero_provider_counts():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "NCLTCH0035782024",
                    "courtName": "NCLT Chennai",
                    "caseType": "CP",
                    "caseStatus": "PENDING",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                },
                "tribunalCaseData": {
                    "cnr": "NCLTCH0035782024",
                    "courtName": "NCLT Chennai",
                    "caseType": "CP",
                    "caseStatus": "PENDING",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "lastHearingDate": "2024-11-06",
                    "hearingCount": 1,
                    "orderCount": 0,
                    "interimOrderCount": 0,
                    "judgmentCount": 0,
                },
            }
        },
        request_kind="import_cnr_preview",
        include_raw=True,
    )

    assert result["matter"].hearing_count == 1
    assert result["matter"].order_count == 0
    assert result["source_index"]["matter:order_count"]["raw_path"] == "$.data.tribunalCaseData.orderCount"


def test_ecourts_uses_tribunal_last_business_date_when_last_hearing_date_missing():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "NCLTCH0035782024",
                    "courtName": "NCLT Chennai",
                    "caseType": "CP",
                    "caseStatus": "PENDING",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                },
                "tribunalCaseData": {
                    "cnr": "NCLTCH0035782024",
                    "courtName": "NCLT Chennai",
                    "caseType": "CP",
                    "caseStatus": "PENDING",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "lastBusinessDate": "2024-11-06",
                    "hearingCount": 1,
                    "orderCount": 0,
                },
            }
        },
        request_kind="import_cnr_preview",
        include_raw=True,
    )

    assert result["matter"].last_hearing_date == "2024-11-06"
    assert result["source_index"]["matter:last_hearing_date"]["raw_path"] == (
        "$.data.tribunalCaseData.lastBusinessDate"
    )


def test_ecourts_does_not_promote_future_last_business_date_to_completed_hearing():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    result = adapter._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "NCLTCH0035782024",
                    "courtName": "NCLT Chennai",
                    "caseType": "CP",
                    "caseStatus": "PENDING",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                },
                "tribunalCaseData": {
                    "cnr": "NCLTCH0035782024",
                    "courtName": "NCLT Chennai",
                    "caseType": "CP",
                    "caseStatus": "PENDING",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "lastBusinessDate": "2099-11-06",
                    "nextHearingDate": "2099-11-06",
                },
            }
        },
        request_kind="import_cnr_preview",
        include_raw=True,
    )

    assert result["matter"].last_hearing_date is None
    assert "matter:last_hearing_date" not in result["source_index"]
    assert any(
        warning["check_id"] == "future_last_hearing_date"
        for warning in result["snapshot"].normalized_payload["quality"]["warnings"]
    )


def test_ecourts_stage_and_disposal_dates_do_not_create_main_status_when_listing_exists():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "courtCaseData": {
                "cnr": "APGU170000142019",
                "courtName": "PRL. CIVIL JUDGE (JUNIOR DIVISION), PONNUR",
                "caseType": "OS",
                "petitioners": ["A"],
                "respondents": ["B"],
                "stageOfCase": "DISMISSED FOR DEFAULT",
                "disposalDate": "2021-02-22",
                "nextHearingDate": "2026-05-14",
            }
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].status is None
    assert result["matter"].stage == "DISMISSED FOR DEFAULT"
    assert result["matter"].next_date == "2026-05-14"


def test_ecourts_not_available_status_does_not_hide_meaningful_case_detail():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "courtCaseData": {
                "cnr": "APGU1E0015662025",
                "caseStatus": "NOT AVAILABLE",
                "statusOfCase": "PENDING",
                "courtName": "PRL. JUNIOR CIVIL JUDGE COURT",
                "caseType": "OS",
                "petitioners": ["A"],
                "respondents": ["B"],
                "nextHearingDate": "2026-06-22",
            }
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].status == "PENDING"
    assert result["matter"].next_date == "2026-06-22"


def test_ecourts_transport_status_is_not_treated_as_case_status():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "status": "SUCCESS",
            "courtCaseData": {
                "cnr": "APGU1E0015662025",
                "courtName": "PRL. JUNIOR CIVIL JUDGE COURT",
                "caseType": "OS",
                "petitioners": ["A"],
                "respondents": ["B"],
                "nextHearingDate": "2026-06-22",
            },
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].status is None
    assert result["matter"].next_date == "2026-06-22"


def test_ecourts_real_stage_is_preserved_without_becoming_status_when_status_empty():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "courtCaseData": {
                "cnr": "DLHC010001232024",
                "caseStatus": "",
                "courtName": "Delhi High Court",
                "caseType": "Writ Petition",
                "petitioners": ["A"],
                "respondents": ["B"],
                "stageOfCase": "HEARD AND RESERVED",
                "nextHearingDate": "2026-06-22",
            }
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].status is None
    assert result["matter"].stage == "HEARD AND RESERVED"
    assert result["matter"].next_date == "2026-06-22"


def test_sync_tracks_provider_stage_purpose_business_and_bench_changes():
    service = LegalMatterSyncService(None, None, None, None, None, None)
    fresh_matter = LegalMatterImportDraft(
        provider=LegalProviderSource.ecourts_india,
        court_type="high_court",
        court_name="Madras High Court, Chennai, Tamil Nadu",
        case_type="CA",
        case_type_full="Civil Appeal",
        case_number="210100048432024",
        filing_number="126303/2024",
        registration_number="4843/2024",
        status="PENDING",
        stage="CALL WITH IAS",
        current_purpose="CALL WITH IAS",
        next_date="2026-06-22",
        last_hearing_date="2026-05-11",
        last_business_text="IA pending call on 22-06-2026.",
        petitioners=["Thyro Laboratories"],
        respondents=["Thyrocare Technologies LTD"],
        judges=["PRL. JR. CIVIL JUDGE"],
    )

    docs = service._change_signal_docs(
        matter={
            "status": "active",
            "next_date": "2026-06-22",
            "court_stage": "EVIDENCE",
            "current_purpose": "EX-PARTE EVIDENCE",
            "last_hearing_date": "2026-02-03",
            "last_business_text": "For plaintiff exparte evidence call on 17-02-2026.",
            "judges": ["OLD BENCH"],
        },
        fresh_matter=fresh_matter,
        provider_status="active",
        created_timeline_count=0,
        created_obligation_count=0,
        warnings=[],
        snapshot_id="snapshot-1",
        existing_signals=[],
    )
    provider_state = service._provider_state_update(fresh_matter, provider_status="active")

    assert "next_date_changed" not in {doc["change_kind"] for doc in docs}
    assert {
        "stage_changed",
        "last_hearing_changed",
        "last_business_changed",
        "bench_changed",
    }.issubset({doc["change_kind"] for doc in docs})
    assert provider_state["court_stage"] == "CALL WITH IAS"
    assert provider_state["current_purpose"] == "CALL WITH IAS"
    assert provider_state["court_name"] == "Madras High Court, Chennai, Tamil Nadu"
    assert provider_state["case_type_full"] == "Civil Appeal"
    assert provider_state["petitioners"] == ["Thyro Laboratories"]
    assert provider_state["respondents"] == ["Thyrocare Technologies LTD"]
    assert provider_state["last_hearing_date"] == "2026-05-11"
    assert provider_state["last_business_text"] == "IA pending call on 22-06-2026."
    assert service._matter_state_changed({"court_name": "HCHC"}, provider_state) is True


def test_sync_party_update_allowed_when_lawyer_has_not_edited_parties():
    service = LegalMatterSyncService(None, None, None, None, None, None)
    provider_state = {
        "court_name": "High Court of Delhi, Delhi",
        "petitioners": ["Corrected Court Petitioner"],
        "respondents": ["Corrected Court Respondent"],
    }

    protected = service._protect_lawyer_owned_party_fields(
        {
            "petitioners": ["Court Petitioner"],
            "respondents": ["Court Respondent"],
        },
        provider_state,
        {
            "matter": {
                "petitioners": ["Court Petitioner"],
                "respondents": ["Court Respondent"],
            }
        },
    )

    assert protected["court_name"] == "High Court of Delhi, Delhi"
    assert protected["petitioners"] == ["Corrected Court Petitioner"]
    assert protected["respondents"] == ["Corrected Court Respondent"]


def test_sync_party_update_does_not_overwrite_lawyer_edited_parties():
    service = LegalMatterSyncService(None, None, None, None, None, None)
    provider_state = {
        "court_name": "High Court of Delhi, Delhi",
        "petitioners": ["Court Returned Petitioner"],
        "respondents": ["Court Returned Respondent"],
    }

    protected = service._protect_lawyer_owned_party_fields(
        {
            "petitioners": ["Yaswanth Chennupati"],
            "respondents": ["Corrected Opponent"],
        },
        provider_state,
        {
            "matter": {
                "petitioners": ["CHENNUPATI YASWANTH"],
                "respondents": ["Court Opponent"],
            }
        },
    )

    assert protected["court_name"] == "High Court of Delhi, Delhi"
    assert "petitioners" not in protected
    assert "respondents" not in protected


def test_sync_party_update_protects_lawyer_casing_and_order_edits():
    service = LegalMatterSyncService(None, None, None, None, None, None)
    provider_state = {
        "petitioners": ["COURT RETURNED PETITIONER"],
        "respondents": ["First Respondent", "Second Respondent"],
    }

    protected = service._protect_lawyer_owned_party_fields(
        {
            "petitioners": ["Court Returned Petitioner"],
            "respondents": ["Second Respondent", "First Respondent"],
        },
        provider_state,
        {
            "matter": {
                "petitioners": ["COURT RETURNED PETITIONER"],
                "respondents": ["First Respondent", "Second Respondent"],
            }
        },
    )

    assert "petitioners" not in protected
    assert "respondents" not in protected


def test_sync_party_update_ignores_whitespace_only_party_drift():
    service = LegalMatterSyncService(None, None, None, None, None, None)
    provider_state = {"petitioners": ["Updated Court Petitioner"]}

    protected = service._protect_lawyer_owned_party_fields(
        {"petitioners": ["Court   Petitioner"]},
        provider_state,
        {"matter": {"petitioners": ["Court Petitioner"]}},
    )

    assert protected["petitioners"] == ["Updated Court Petitioner"]


def test_sync_party_update_protects_only_the_side_lawyer_edited():
    service = LegalMatterSyncService(None, None, None, None, None, None)
    provider_state = {
        "petitioners": ["Updated Court Petitioner"],
        "respondents": ["Updated Court Respondent"],
    }

    protected = service._protect_lawyer_owned_party_fields(
        {
            "petitioners": ["Lawyer Corrected Petitioner"],
            "respondents": ["Court Respondent"],
        },
        provider_state,
        {
            "matter": {
                "petitioners": ["Court Petitioner"],
                "respondents": ["Court Respondent"],
            }
        },
    )

    assert "petitioners" not in protected
    assert protected["respondents"] == ["Updated Court Respondent"]


def test_sync_clears_stale_placeholder_advocates_after_normalization_drops_them():
    service = LegalMatterSyncService(None, None, None, None, None, None)
    fresh_matter = LegalMatterImportDraft(
        provider=LegalProviderSource.ecourts_india,
        advocates=[],
        respondent_advocates=[],
    )

    cleaned = service._clear_stale_provider_placeholders(
        {
            "advocates": ["NA"],
            "respondent_advocates": ["Not Available"],
        },
        {},
        fresh_matter,
    )

    assert cleaned["advocates"] == []
    assert cleaned["respondent_advocates"] == []


def test_sync_does_not_clear_real_advocate_names_when_provider_has_no_names():
    service = LegalMatterSyncService(None, None, None, None, None, None)
    fresh_matter = LegalMatterImportDraft(
        provider=LegalProviderSource.ecourts_india,
        advocates=[],
        respondent_advocates=[],
    )

    cleaned = service._clear_stale_provider_placeholders(
        {
            "advocates": ["A. Kumar"],
            "respondent_advocates": ["Counsel R"],
        },
        {},
        fresh_matter,
    )

    assert "advocates" not in cleaned
    assert "respondent_advocates" not in cleaned


def test_sync_preserves_proceeding_status_as_stage_when_stage_missing():
    service = LegalMatterSyncService(None, None, None, None, None, None)
    fresh_matter = LegalMatterImportDraft(
        provider=LegalProviderSource.ecourts_india,
        status="PART HEARD",
        next_date=None,
    )

    provider_state = service._provider_state_update(fresh_matter, provider_status="active")
    docs = service._change_signal_docs(
        matter={"status": "active", "court_stage": None, "current_purpose": None},
        fresh_matter=fresh_matter,
        provider_status="active",
        created_timeline_count=0,
        created_obligation_count=0,
        warnings=[],
        snapshot_id="snapshot-1",
        existing_signals=[],
    )

    assert provider_state["court_stage"] == "PART HEARD"
    assert provider_state["current_purpose"] == "PART HEARD"
    assert any(doc["change_kind"] == "stage_changed" and doc["new_value"] == "PART HEARD" for doc in docs)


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


def test_ecourts_initial_import_does_not_emit_baseline_change_signals():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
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
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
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
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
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


def test_ecourts_disposed_order_date_is_not_reported_next_listing():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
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
    assert any(
        warning["check_id"] == "terminal_next_date_not_listing"
        for warning in result["snapshot"].normalized_payload["quality"]["warnings"]
    )


def test_ecourts_dismissed_order_date_is_not_reported_next_listing():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "APHC010571632023",
            "courtName": "APHC",
            "caseType": "WP_C",
            "caseStatus": "DISMISSED AS WITHDRAWN",
            "nextHearingDate": "2023-05-04",
            "petitioners": ["A"],
            "respondents": ["B"],
            "judgmentOrders": [{"filename": "final-order.pdf", "orderDate": "2023-05-04"}],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].status == "DISMISSED AS WITHDRAWN"
    assert result["matter"].next_date is None
    assert any(
        warning["check_id"] == "terminal_next_date_not_listing"
        for warning in result["snapshot"].normalized_payload["quality"]["warnings"]
    )


def test_ecourts_terminal_case_preserves_future_action_after_order_date():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "DLHC010198332022",
            "courtName": "Delhi High Court",
            "caseType": "CS(COMM)",
            "caseStatus": "DISPOSED",
            "nextHearingDate": "2026-07-08",
            "decisionDate": "2026-04-30",
            "lastHearingDate": "2026-04-30",
            "petitioners": ["A"],
            "respondents": ["B"],
            "judgmentOrders": [{"filename": "final-order.pdf", "orderDate": "2026-04-30"}],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].status == "DISPOSED"
    assert result["matter"].next_date == "2026-07-08"


def test_ecourts_allowed_order_only_status_uses_order_date_as_terminal_date():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "SCIN010004332021",
            "courtName": "Supreme Court of India",
            "caseType": "SLP",
            "caseStatus": "ALLOWED",
            "nextHearingDate": "2021-10-08",
            "petitioners": ["A"],
            "respondents": ["B"],
            "judgmentOrders": [{"orderDate": "2021-10-08", "orderUrl": "order-11.pdf"}],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=True)

    assert result["matter"].status == "ALLOWED"
    assert result["matter"].next_date is None
    assert "matter:next_date" not in result["source_index"]
    assert any(
        warning["check_id"] == "terminal_next_date_not_listing"
        for warning in result["snapshot"].normalized_payload["quality"]["warnings"]
    )


def test_ecourts_terminal_case_does_not_use_interim_order_as_terminal_date():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "DLHC010198332022",
            "courtName": "Delhi High Court",
            "caseType": "CS(COMM)",
            "caseStatus": "DISPOSED",
            "nextHearingDate": "2026-07-08",
            "petitioners": ["A"],
            "respondents": ["B"],
            "interimOrders": [{"filename": "interim-order.pdf", "orderDate": "2026-07-08"}],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=True)

    assert result["matter"].status == "DISPOSED"
    assert result["matter"].next_date == "2026-07-08"
    assert not any(
        warning["check_id"] == "terminal_next_date_not_listing"
        for warning in result["snapshot"].normalized_payload["quality"]["warnings"]
    )


def test_ecourts_stay_vacated_status_is_active_not_stayed():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "APHC010571632023",
            "courtName": "APHC",
            "caseType": "WP_C",
            "caseStatus": "STAY VACATED",
            "nextHearingDate": "2026-05-20",
            "petitioners": ["A"],
            "respondents": ["B"],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].status == "STAY VACATED"
    assert result["matter"].next_date == "2026-05-20"


def test_ecourts_stay_rejected_status_preserves_next_date():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
    raw = {
        "data": {
            "cnr": "APHC010571632023",
            "courtName": "APHC",
            "caseType": "WP_C",
            "caseStatus": "STAY REJECTED",
            "nextHearingDate": "2026-05-20",
            "petitioners": ["A"],
            "respondents": ["B"],
        }
    }

    result = adapter._normalize_case_detail(raw, request_kind="case_by_cnr", include_raw=False)

    assert result["matter"].status == "STAY REJECTED"
    assert result["matter"].next_date == "2026-05-20"


def test_ecourts_case_status_prefers_court_status_over_provider_status():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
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
    assert result["matter"].next_date == "2023-05-04"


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


def test_ecourts_case_detail_uses_live_next_hearing_alias_without_false_warning():
    adapter = _ecourts_provider(LegalVerticalSettings(ecourts_india_api_token="token"))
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
