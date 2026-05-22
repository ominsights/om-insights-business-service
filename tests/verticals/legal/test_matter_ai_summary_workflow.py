from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from models.verticals.legal import ConfirmLegalMatterImportRequest, ImportLegalMatterPreviewRequest
from services.context_engine.errors import ContextEngineTimeoutError
from services.verticals.legal.config import LegalVerticalSettings
from tests.verticals.legal.test_import_service import (
    FakeMatterAISummaryTransport,
    build_service,
)


class _TimeoutContextEngineAdapter:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def extract_structured(self, payload: dict, *, request_id: str | None = None):
        self.calls.append({"payload": payload, "request_id": request_id})
        raise ContextEngineTimeoutError("Structured extraction timed out")


class _InvalidJSONContextEngineAdapter:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def extract_structured(self, payload: dict, *, request_id: str | None = None):
        self.calls.append({"payload": payload, "request_id": request_id})
        return {"response": "not json at all"}


def test_request_matter_ai_summary_generation_is_idempotent_for_same_source_hash():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    normalized_payload = _normalized_payload("DLHC010001232026")

    first = service.request_matter_ai_summary_generation(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-1",
        normalized_payload=normalized_payload,
        generated_by="user-1",
    )
    second = service.request_matter_ai_summary_generation(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-1",
        normalized_payload=normalized_payload,
        generated_by="user-1",
    )

    assert first["summary_id"] == second["summary_id"]
    assert len(service.matter_ai_summary_repository.rows) == 1
    assert len(transport.messages) == 1
    assert transport.messages[0]["deduplication_id"] == first["idempotency_key"]
    assert service.matter_ai_summary_repository.rows[0]["queued_at"] is not None


def test_source_hash_change_marks_previous_summary_stale_and_links_supersession():
    service, *_ = build_service()
    payload_a = _normalized_payload("DLHC010001232026", title="Original Matter")
    payload_b = _normalized_payload("DLHC010001232026", title="Refreshed Matter")
    summary_a, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id="matter-1",
        source_snapshot_id="snapshot-a",
        source_normalized_hash=service.matter_ai_summary_repository.normalized_hash(payload_a),
        generated_by="user-1",
    )
    service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=summary_a["summary_id"],
        summary_sections={"case_overview": "old"},
        research_results={},
        warnings=[],
        model_metadata={},
    )

    summary_b = service.request_matter_ai_summary_generation(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-b",
        normalized_payload=payload_b,
        generated_by="user-1",
    )

    stale_a = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=summary_a["summary_id"],
    )
    assert stale_a["status"] == "stale"
    assert stale_a["stale_at"] is not None
    assert summary_b["status"] == "pending"
    assert summary_b["supersedes_summary_id"] == summary_a["summary_id"]


@pytest.mark.asyncio
async def test_ce_timeout_marks_summary_failed_without_breaking_import_confirm():
    service, *_ = build_service()
    service.context_engine_adapter = _TimeoutContextEngineAdapter()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        ConfirmLegalMatterImportRequest(snapshot_id=preview.snapshot_id, client_role="petitioner"),
        generated_by="user-1",
    )
    pending = service.matter_ai_summary_repository.rows[0]

    failed = service.process_matter_ai_summary_message(
        _worker_message("business-1", confirmed.matter_id, preview.snapshot_id, pending)
    )

    assert confirmed.matter_id
    assert failed["status"] == "failed"
    assert "timed out" in failed["failure_reason"].lower()
    assert service.context_engine_adapter.calls


@pytest.mark.asyncio
async def test_invalid_ce_summary_response_marks_failed_with_schema_reason():
    service, *_ = build_service()
    service.context_engine_adapter = _InvalidJSONContextEngineAdapter()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        ConfirmLegalMatterImportRequest(snapshot_id=preview.snapshot_id, client_role="petitioner"),
        generated_by="user-1",
    )
    pending = service.matter_ai_summary_repository.rows[0]

    failed = service.process_matter_ai_summary_message(
        _worker_message("business-1", confirmed.matter_id, preview.snapshot_id, pending)
    )

    assert failed["status"] == "failed"
    assert "invalid json" in failed["failure_reason"].lower()
    assert failed["model_metadata"]["raw_response_status"] == "invalid_schema"


def test_build_matter_ai_summary_brief_respects_size_cap_and_preserves_core_fields():
    service, *_ = build_service()
    service.settings = LegalVerticalSettings(matter_ai_summary_matter_brief_max_chars=5000)
    matter = {
        "matter_id": "matter-1",
        "title": "Alpha v Beta",
        "cnr_number": "DLHC010001232026",
        "court_name": "Delhi High Court",
        "petitioners": ["Alpha"],
        "respondents": ["Beta"],
        "acts_sections": ["Section 5 Limitation Act"],
    }
    payload = _normalized_payload("DLHC010001232026", title="Alpha v Beta")
    payload["timeline_events"] = [
        {
            "event_date": f"2026-01-{(index % 28) + 1:02d}",
            "event_type": "hearing",
            "title": f"Timeline event {index}",
            "description": "Long timeline description " * 8,
            "business_text": "Court took up the matter.",
            "source_ref": f"event-{index}",
        }
        for index in range(200)
    ]
    payload["orders"] = [
        {
            "order_date": f"2026-02-{(index % 28) + 1:02d}",
            "title": f"Order {index}",
            "filename": f"order-{index}.pdf",
            "text_excerpt": "Long order excerpt " * 12,
            "source_ref": f"order-{index}",
            "pdf_status": "available",
        }
        for index in range(50)
    ]

    brief = service._build_matter_ai_summary_brief(matter=matter, normalized_payload=payload)
    serialized = json.dumps(brief, sort_keys=True, separators=(",", ":"), default=str)

    assert len(serialized) <= 5000
    assert brief["truncated"] is True
    assert brief["matter"]["cnr_number"] == "DLHC010001232026"
    assert brief["matter"]["court_name"] == "Delhi High Court"
    assert brief["procedural_posture"]["latest_timeline_event"]["title"] == "Timeline event 199"
    assert brief["procedural_posture"]["latest_order"]["title"] == "Order 49"
    assert "Timeline event 100" not in serialized
    assert "Order 25" not in serialized
    assert "recent_orders" in brief["truncated_sections"]
    assert "timeline_highlights" in brief["truncated_sections"]


def test_build_matter_ai_summary_brief_preserves_provider_evidence_for_llm_context():
    service, *_ = build_service()
    service.settings = LegalVerticalSettings(matter_ai_summary_matter_brief_max_chars=12000)
    matter = {
        "matter_id": "matter-1",
        "title": "Alpha v Beta",
        "cnr_number": "DLHC010001232026",
        "court_name": "Delhi High Court",
        "court_type": "high_court",
        "case_type": "CS",
        "case_number": "CS 12/2026",
        "filing_number": "F 45/2026",
        "registration_number": "REG 78/2026",
        "court_stage": "Arguments",
        "current_purpose": "Arguments on maintainability",
        "client_role": "petitioner",
        "petitioners": ["Alpha"],
        "respondents": ["Beta"],
        "respondent_advocates": ["Counsel B"],
        "acts_sections": ["Section 5 Limitation Act"],
        "next_date": "2026-06-01",
        "filing_date": "2026-01-01",
        "registration_date": "2026-01-05",
        "last_hearing_date": "2026-05-15",
        "last_business_text": "Court directed parties to file written submissions.",
        "judges": ["Justice Example"],
        "district": "New Delhi",
        "state": "Delhi",
        "hearing_count": 7,
        "order_count": 3,
    }
    payload = _normalized_payload("DLHC010001232026", title="Alpha v Beta")
    payload.update(
        {
            "timeline_events": [
                {
                    "event_date": "2026-01-01",
                    "event_type": "filing",
                    "title": "Filing",
                    "business_text": "Matter filed.",
                    "source_ref": "event-1",
                },
                {
                    "event_date": "2026-05-15",
                    "event_type": "hearing",
                    "title": "Arguments",
                    "business_text": "Written submissions directed.",
                    "next_purpose": "Further arguments",
                    "next_hearing_date": "2026-06-01",
                    "source_ref": "event-2",
                },
            ],
            "orders": [
                {
                    "order_id": "order-1",
                    "order_date": "2026-05-15",
                    "title": "Written submissions order",
                    "text_excerpt": "Parties shall file written submissions within two weeks.",
                    "source_ref": "order-1",
                    "pdf_status": "available",
                    "document_id": "doc-order-1",
                    "text_available": True,
                }
            ],
            "court_context": {
                "court_hierarchy": "high_court",
                "court_code_label": "Delhi High Court",
                "bench_name": "Single Bench",
            },
            "alternate_identifiers": [
                {"identifier_type": "internal_case_number", "value": "INT-12", "source_ref": "courtCaseData"}
            ],
            "legal_provisions": [
                {
                    "raw_text": "Section 5 Limitation Act",
                    "act_name": "Limitation Act",
                    "provision_reference": "Section 5",
                    "provision_family": "limitation",
                    "source_ref": "courtCaseData.acts[0]",
                }
            ],
            "parties": [
                {"side": "petitioner", "name": "Alpha", "advocates": ["Counsel A"], "source_ref": "party-1"},
                {"side": "respondent", "name": "Beta", "advocates": ["Counsel B"], "source_ref": "party-2"},
            ],
            "procedural_signals": [
                {
                    "signal_kind": "reply_direction",
                    "event_date": "2026-05-15",
                    "text_excerpt": "Written submissions directed.",
                    "source_ref": "event-2",
                    "extraction_status": "hint_only_needs_review",
                }
            ],
            "monetary_direction_hints": [
                {
                    "hint_kind": "costs",
                    "event_date": "2026-05-15",
                    "text_excerpt": "Costs to be considered.",
                    "source_ref": "event-2",
                    "extraction_status": "hint_only_needs_review",
                }
            ],
            "applications": [
                {
                    "ia_number": "IA 1/2026",
                    "particular": "Stay application",
                    "classification": "interim_relief",
                    "filed_by": "Petitioner",
                    "status": "Pending",
                }
            ],
            "process_events": [
                {
                    "process_id": "PROC-1",
                    "process_date": "2026-02-01",
                    "title": "Notice",
                    "status": "Served",
                    "recipient": "Beta",
                    "service_outcome": "served",
                }
            ],
            "registry_defects": [
                {
                    "family": "registry_defect",
                    "record": {"defect": "Court fee deficit"},
                    "source_text": "Court fee deficit",
                    "source_ref": "defect-1",
                }
            ],
            "criminal_context": {"record": {"firNumber": "123/2024"}, "source_ref": "fir-1"},
            "connected_matters": [
                {"relationship": "linked", "case_number": "CS 13/2026", "source_ref": "linked-1"}
            ],
            "lower_court_context": [
                {
                    "court_name": "Trial Court",
                    "case_number": "TC 1/2025",
                    "decision_date": "2025-12-20",
                    "outcome": "dismissed",
                    "source_ref": "lower-1",
                }
            ],
            "caveats": [{"family": "caveat", "record": {"caveatNo": "CAV/1/2026"}, "source_ref": "caveat-1"}],
            "cause_list_entries": [
                {"listing_date": "2026-06-01", "listing_no": "14", "court_no": "1", "judge": "Justice Example"}
            ],
            "provider_analysis": {
                "items": [
                    {
                        "analysis_type": "case",
                        "record": {"summary": "Provider says delay condonation is central."},
                        "trust_state": "provider_ai_needs_review",
                    }
                ]
            },
            "quality": {
                "archetype": {"primary": "civil", "tags": ["civil"], "confidence": "medium"},
                "source_coverage": {"applications": 1, "process_events": 1},
                "warnings": [
                    {
                        "check_id": "ia_count_consistent",
                        "status": "warning",
                        "severity": "medium",
                        "message": "Provider count mismatch",
                        "source_ref": "courtCaseData.iaCount",
                    }
                ],
            },
        }
    )

    brief = service._build_matter_ai_summary_brief(matter=matter, normalized_payload=payload)

    assert brief["schema_version"] == "legal_matter_ai_summary_brief.v1"
    assert brief["truncated"] is False
    assert brief["matter"]["case_number"] == "CS 12/2026"
    assert brief["matter"]["respondent_advocates"] == ["Counsel B"]
    assert brief["procedural_posture"]["latest_order"]["document_id"] == "doc-order-1"
    provider_evidence = brief["provider_evidence"]
    assert provider_evidence["legal_provisions"][0]["provision_reference"] == "Section 5"
    assert provider_evidence["applications"][0]["classification"] == "interim_relief"
    assert provider_evidence["process_events"][0]["service_outcome"] == "served"
    assert provider_evidence["registry_defects"][0]["record"]["defect"] == "Court fee deficit"
    assert provider_evidence["lower_court_context"][0]["case_number"] == "TC 1/2025"
    assert provider_evidence["provider_analysis"][0]["trust_state"] == "provider_ai_needs_review"
    assert brief["source_quality"]["archetype"]["primary"] == "civil"
    assert brief["source_quality"]["warnings"][0]["check_id"] == "ia_count_consistent"


def test_build_matter_ai_summary_brief_enforces_cap_for_large_provider_objects():
    service, *_ = build_service()
    service.settings = LegalVerticalSettings(matter_ai_summary_matter_brief_max_chars=2000)
    matter = {
        "matter_id": "matter-1",
        "title": "Alpha v Beta",
        "cnr_number": "DLHC010001232026",
        "court_name": "Delhi High Court",
        "case_number": "CS 12/2026",
        "petitioners": ["Alpha"],
        "respondents": ["Beta"],
        "acts_sections": ["Section 5 Limitation Act"],
    }
    payload = _normalized_payload("DLHC010001232026", title="Alpha v Beta")
    payload.update(
        {
            "court_context": {f"court_key_{index}": "Court context value " * 20 for index in range(30)},
            "criminal_context": {
                "record": {f"fir_key_{index}": "Criminal context value " * 20 for index in range(30)}
            },
            "provider_analysis": {
                "items": [
                    {
                        "analysis_type": "case",
                        "record": {f"analysis_key_{index}": "Provider analysis value " * 20 for index in range(30)},
                        "trust_state": "provider_ai_needs_review",
                    }
                ]
            },
            "quality": {
                "archetype": {
                    "primary": "civil",
                    "tags": [f"tag-{index}" for index in range(20)],
                    "confidence": "medium",
                    "reasons": ["large provider object"] * 20,
                },
                "source_coverage": {f"family_{index}": index for index in range(100)},
                "warnings": [
                    {
                        "check_id": f"warning-{index}",
                        "status": "warning",
                        "severity": "medium",
                        "message": "Warning text " * 20,
                        "source_ref": f"source-{index}",
                    }
                    for index in range(20)
                ],
            },
        }
    )

    brief = service._build_matter_ai_summary_brief(matter=matter, normalized_payload=payload)
    serialized = json.dumps(brief, sort_keys=True, separators=(",", ":"), default=str)

    assert len(serialized) <= 2000
    assert brief["matter"]["cnr_number"] == "DLHC010001232026"
    assert brief["matter"]["case_number"] == "CS 12/2026"
    assert "source_quality.source_coverage" in brief["truncated_sections"]
    assert "provider_evidence.provider_analysis" in brief["truncated_sections"]


def _normalized_payload(cnr_number: str, *, title: str = "Alpha v Beta") -> dict:
    return {
        "matter": {
            "title": title,
            "cnr_number": cnr_number,
            "court_name": "Delhi High Court",
            "case_type": "CS",
            "status": "pending",
            "petitioners": ["Alpha"],
            "respondents": ["Beta"],
            "acts_sections": ["Section 5 Limitation Act"],
        },
        "timeline_events": [{"title": "Filing", "event_date": "2026-01-01"}],
        "orders": [{"title": "Initial order", "order_date": "2026-01-02"}],
        "obligation_candidates": [],
        "change_signals": [],
        "normalized_at": datetime.now(timezone.utc).isoformat(),
    }


def _worker_message(business_id: str, matter_id: str, snapshot_id: str, pending: dict) -> dict:
    return {
        "schema_version": "1.0.0",
        "action": "generate_legal_matter_ai_summary",
        "business_id": business_id,
        "matter_id": matter_id,
        "summary_id": pending["summary_id"],
        "source_snapshot_id": snapshot_id,
        "source_normalized_hash": pending["source_normalized_hash"],
        "user_id": "user-1",
        "idempotency_key": pending["idempotency_key"],
    }
