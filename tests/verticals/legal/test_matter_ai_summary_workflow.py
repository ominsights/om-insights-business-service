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
    assert "Timeline event 199" not in serialized
    assert "Order 49" not in serialized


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
