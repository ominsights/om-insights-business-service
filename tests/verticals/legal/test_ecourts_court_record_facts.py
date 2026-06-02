from __future__ import annotations

from adapters.verticals.legal.ecourts_india import (
    EcourtsIndiaCourtDataAdapter as RawEcourtsIndiaCourtDataAdapter,
)
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.providers.ecourts_india import EcourtsIndiaCourtDataProvider


def _provider() -> EcourtsIndiaCourtDataProvider:
    return EcourtsIndiaCourtDataProvider(
        RawEcourtsIndiaCourtDataAdapter(LegalVerticalSettings(ecourts_india_api_token="token"))
    )


def test_ecourts_normalized_payload_is_lean_court_record_facts_contract():
    result = _provider()._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "DLHC010001232024",
                    "caseStatus": "PENDING",
                    "courtName": "Delhi High Court",
                    "cnrCourtCode": "DLHC01",
                    "caseType": "WP",
                    "filingNumber": "FILING/1/2026",
                    "registrationDate": "2026-01-02",
                    "registrationNumber": "WP/1/2026",
                    "caseNumber": "WP 1/2026",
                    "petitioners": ["Alpha"],
                    "respondents": ["Beta"],
                    "nextHearingDate": "2099-06-22",
                    "lastHearingDate": "2026-05-11",
                    "stageOfCase": "CALL WITH IAS",
                    "purpose": "CALL WITH IAS",
                },
                "descriptions": {
                    "enumLookup": {
                        "caseType": {"WP": "Writ Petition"},
                        "caseStatus": {"PENDING": "Pending"},
                        "courtCode": {"DLHC01": "Delhi High Court"},
                    }
                },
            }
        },
        request_kind="import_cnr_preview",
        include_raw=True,
    )

    facts = result["court_record_facts"]
    normalized = result["snapshot"].normalized_payload

    assert "matter" not in result
    assert set(normalized) == {
        "court_record_facts",
        "timeline_events",
        "orders",
        "applications",
        "obligation_candidates",
        "change_signals",
    }
    assert normalized["applications"] == []
    assert "provider_transport" not in normalized
    assert "quality" not in normalized
    assert "source_index" not in normalized
    assert normalized["court_record_facts"]["cnr_number"] == "DLHC010001232024"
    assert facts.case_status == "PENDING"
    assert facts.case_status_label == "Pending"
    assert facts.case_type == "WP"
    assert facts.case_type_label == "Writ Petition"
    assert facts.next_date == "2099-06-22"
    assert facts.last_hearing_date == "2026-05-11"
    assert not hasattr(facts, "stage")
    assert not hasattr(facts, "current_purpose")


def test_ecourts_court_record_facts_use_targeted_tribunal_and_enum_fallbacks():
    result = _provider()._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "NCLTKC0007392023",
                    "caseStatus": "PENDING",
                    "cnrCourtCode": "NCLTKC0",
                    "caseType": "CP_IBC",
                    "filingNumber": "FILING/1/2023",
                    "registrationDate": "2023-01-02",
                    "petitioners": ["JM Financial ARC"],
                    "respondents": ["KG Paul"],
                },
                "tribunalCaseData": {
                    "courtName": "NCLT Kochi",
                    "caseNumber": "CP(IB)/1/KOB/2023",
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

    facts = result["court_record_facts"]

    assert facts.court_name == "NCLT Kochi"
    assert facts.case_number == "CP(IB)/1/KOB/2023"
    assert facts.case_type_label == "Company Petition (IBC)"
    assert result["source_index"]["court_record_facts:court_name"]["raw_path"] == (
        "$.data.tribunalCaseData.courtName"
    )
    assert result["source_index"]["court_record_facts:case_number"]["raw_path"] == (
        "$.data.tribunalCaseData.caseNumber"
    )


def test_ecourts_court_record_facts_use_enum_court_name_when_direct_value_is_generic():
    result = _provider()._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "HCMA011752952024",
                    "caseStatus": "PENDING",
                    "courtName": "HCHC",
                    "cnrCourtCode": "HCMA01",
                    "caseType": "CA",
                    "filingNumber": "FILING/1/2024",
                    "registrationDate": "2024-01-02",
                    "petitioners": ["Alpha"],
                    "respondents": ["Beta"],
                },
                "descriptions": {
                    "enumLookup": {
                        "courtCode": {"HCMA01": "Madras High Court, Chennai, Tamil Nadu"},
                    }
                },
            }
        },
        request_kind="case_by_cnr",
        include_raw=True,
    )

    assert result["court_record_facts"].court_name == "Madras High Court, Chennai, Tamil Nadu"


def test_ecourts_next_date_is_withheld_for_terminal_or_past_provider_dates():
    provider = _provider()

    disposed = provider._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "DLND020047882015",
                    "caseStatus": "DISPOSED",
                    "courtName": "Chief Metropolitan Magistrate",
                    "caseType": "CC",
                    "filingNumber": "FILING/1/2015",
                    "registrationDate": "2015-01-02",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "decisionDate": "2018-07-07",
                    "nextHearingDate": "2018-07-07",
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=True,
    )
    stale_active = provider._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "APGU170000142019",
                    "caseStatus": "PENDING",
                    "courtName": "Prl. Civil Judge",
                    "caseType": "OS",
                    "filingNumber": "FILING/1/2019",
                    "registrationDate": "2019-01-02",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "nextHearingDate": "2020-05-07",
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=True,
    )

    assert disposed["court_record_facts"].next_date is None
    assert stale_active["court_record_facts"].next_date is None
    assert "court_record_facts:next_date" not in disposed["source_index"]
    assert "court_record_facts:next_date" not in stale_active["source_index"]


def test_ecourts_last_hearing_date_uses_explicit_field_only():
    result = _provider()._normalize_case_detail(
        {
            "data": {
                "courtCaseData": {
                    "cnr": "NCLTDL0089582019",
                    "caseStatus": "PENDING",
                    "courtName": "NCLT New Delhi",
                    "caseType": "CP_IB",
                    "filingNumber": "FILING/1/2019",
                    "registrationDate": "2019-01-02",
                    "petitioners": ["A"],
                    "respondents": ["B"],
                    "historyOfCaseHearings": [
                        {
                            "businessOnDate": "2026-03-25",
                            "hearingDate": "2099-05-07",
                            "purposeOfListing": "Arguments",
                        }
                    ],
                }
            }
        },
        request_kind="case_by_cnr",
        include_raw=True,
    )

    assert result["court_record_facts"].last_hearing_date is None
    assert "court_record_facts:last_hearing_date" not in result["source_index"]
