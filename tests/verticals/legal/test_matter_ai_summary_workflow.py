from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from models.verticals.legal import (
    ConfirmLegalMatterImportRequest,
    CreateLegalMatterRequest,
    ImportLegalMatterPreviewRequest,
    LinkLegalMatterDocumentsRequest,
    LogLegalHearingOutcomeRequest,
    UpdateLegalMatterRequest,
)
from models.verticals.legal.fingerprints import enrichment_summary_input_hash
from services.context_engine.errors import ContextEngineTimeoutError
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.matters.source_context.fingerprint import LegalBriefSourceFingerprintBuilder
from services.verticals.legal.matters.source_context.packet_builder import MatterSourcePacketBuilder
from services.verticals.legal.matters.source_context.source_ref_resolver import MatterSourceRefResolver
from services.verticals.legal.matters.summary.enrichment.current_status import LegalMatterCurrentStatusProjector
from services.verticals.legal.matters.summary.enrichment.patch_applier import LegalMatterSummaryPatchApplier
from services.verticals.legal.policies.matter_summary_temporal_truth import LegalMatterSummaryTemporalGuard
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


class _InvalidThenSummaryContextEngineAdapter:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def extract_structured(self, payload: dict, *, request_id: str | None = None):
        self.calls.append({"payload": payload, "request_id": request_id})
        if len(self.calls) == 1:
            return {
                "structured_data": {
                    "status": "failed",
                    "degradation_level": "full",
                    "degraded_reason": "Template output validation failed before producing matter_ai_summary",
                    "candidates": [],
                },
                "model_name": "unit-test-summary-model",
                "token_usage": {"total": 0},
                "tools_used": ["legal_case_summary_generation"],
            }
        return {
            "structured_data": {
                "status": "completed",
                "matter_ai_summary": {
                    "summary_sections": {
                        "case_overview": "Recovered summary after schema retry.",
                        "current_status": "Pending before the court.",
                        "key_issues": [],
                        "risk_flags": [],
                        "lawyer_attention_points": [],
                        "source_refs": [],
                    },
                    "research_results": {},
                    "warnings": [],
                },
            },
            "model_name": "unit-test-summary-model",
            "token_usage": {"total": 111},
            "tools_used": ["legal_case_summary_generation"],
        }


class _PatchContextEngineAdapter:
    def __init__(self, patch: dict, *, artifact_outputs: dict | None = None) -> None:
        self.patch = patch
        self.artifact_outputs = artifact_outputs or {}
        self.calls: list[dict] = []

    def extract_structured(self, payload: dict, *, request_id: str | None = None):
        self.calls.append({"payload": payload, "request_id": request_id})
        return {
            "status": "completed",
            "structured_data": {
                "matter_ai_summary_patch": self.patch,
                "artifact_outputs": self.artifact_outputs,
            },
            "model_name": "unit-test-enrichment-model",
            "token_usage": {"total": 222},
        }


class _InvalidThenPatchContextEngineAdapter(_PatchContextEngineAdapter):
    def extract_structured(self, payload: dict, *, request_id: str | None = None):
        self.calls.append({"payload": payload, "request_id": request_id})
        if len(self.calls) == 1:
            return {
                "structured_data": {
                    "status": "failed",
                    "degradation_level": "full",
                    "degraded_reason": "Template output validation failed before producing matter_ai_summary_patch",
                    "candidates": [],
                },
                "model_name": "unit-test-enrichment-model",
                "token_usage": {"total": 0},
                "tools_used": ["legal_case_summary_enrichment"],
            }
        return {
            "status": "completed",
            "structured_data": {
                "matter_ai_summary_patch": self.patch,
                "artifact_outputs": self.artifact_outputs,
            },
            "model_name": "unit-test-enrichment-model",
            "token_usage": {"total": 222},
            "tools_used": ["legal_case_summary_enrichment"],
        }


class _FailingSummaryTransport:
    def send_summary_message(self, **_kwargs):
        raise RuntimeError("sqs unavailable")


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


def test_request_matter_ai_summary_generation_can_use_local_worker_without_sqs(monkeypatch):
    service, *_ = build_service()
    service.settings = LegalVerticalSettings(matter_ai_summary_local_worker_enabled=True)
    normalized_payload = _normalized_payload("DLHC010001232026")
    local_messages: list[dict] = []

    def capture_local_worker(*, message: dict, action: str, target):
        local_messages.append({"message": message, "action": action, "target": target})

    monkeypatch.setattr(service, "_start_local_summary_worker", capture_local_worker)

    summary = service.request_matter_ai_summary_generation(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-1",
        normalized_payload=normalized_payload,
        generated_by="user-1",
    )

    assert summary["status"] == "pending"
    assert service.matter_ai_summary_repository.rows[0]["queued_at"] is not None
    assert local_messages[0]["action"] == "generate"
    assert local_messages[0]["message"]["action"] == "generate_legal_matter_ai_summary"
    assert local_messages[0]["target"] == service.process_matter_ai_summary_message


def test_enrichment_without_queue_or_local_worker_fails_visibly_not_pending_forever():
    service, *_ = build_service()
    service.settings = LegalVerticalSettings(matter_ai_summary_local_worker_enabled=False)
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    _completed_base_summary(service, matter["matter_id"])
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="New lawyer note after summary."),
    )

    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    failed = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=refresh["summary_id"],
    )

    assert refresh["refresh_status"] == "failed"
    assert failed["status"] == "failed"
    assert failed["failure_reason"] == "Legal matter AI summary queue is not configured"


def test_failed_summary_retry_clears_stale_result_fields():
    service, *_ = build_service()
    retry_manifest = {
        "court_snapshot": {
            "source_id": "snapshot-2",
            "source_hash": "source-hash-retry",
            "summary_relevant_signal_keys": ["status_changed:disposed"],
        },
        "documents": [],
        "notes": [],
    }
    summary, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id="matter-1",
        source_snapshot_id="snapshot-1",
        summary_source_hash="source-hash",
        generated_by="user-1",
        summary_input_hash="summary-input-hash",
        source_manifest={},
    )
    service.matter_ai_summary_repository.rows[0].update(
        {
            "summary_sections": {"lawyer_attention_points": ["stale point"]},
            "research_results": {"authority_refs": ["stale authority"]},
            "warnings": [{"code": "STALE"}],
            "model_metadata": {"raw_response_status": "stale"},
            "change_log": [{"section": "lawyer_attention_points"}],
            "patch_history": [{"status": "accepted"}],
            "source_signal_hints": {"possible_obligations": [{"signal_type": "stale"}]},
        },
    )
    service.matter_ai_summary_repository.mark_failed(
        business_id="business-1",
        summary_id=summary["summary_id"],
        failure_reason="transient failure",
    )

    retry, created = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id="matter-1",
        source_snapshot_id="snapshot-2",
        summary_source_hash="source-hash-retry",
        generated_by="user-2",
        generation_mode="court_refresh",
        summary_input_hash="summary-input-hash",
        base_summary_id="summary-base-1",
        source_delta_hash="delta-hash-1",
        source_manifest=retry_manifest,
        refresh_reason="court_refresh",
    )

    assert created is False
    assert retry["status"] == "pending"
    assert retry["source_snapshot_id"] == "snapshot-2"
    assert retry["summary_source_hash"] == "source-hash-retry"
    assert retry["generation_mode"] == "court_refresh"
    assert retry["base_summary_id"] == "summary-base-1"
    assert retry["source_delta_hash"] == "delta-hash-1"
    assert retry["source_manifest"] == retry_manifest
    assert retry["refresh_reason"] == "court_refresh"
    assert retry["summary_sections"] == {}
    assert retry["research_results"] == {}
    assert retry["warnings"] == []
    assert retry["model_metadata"] == {}
    assert retry["change_log"] == []
    assert retry["patch_history"] == []
    assert retry["source_signal_hints"] == {}


@pytest.mark.asyncio
async def test_failed_initial_summary_status_allows_source_backed_retry():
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
    service.process_matter_ai_summary_message(
        _worker_message("business-1", confirmed.matter_id, preview.snapshot_id, pending)
    )

    status = service.get_matter_ai_summary_status(
        business_id="business-1",
        matter_id=confirmed.matter_id,
    )

    assert status["can_refresh"] is True
    assert status["refresh_mode"] == "initial_retry_required"
    assert status["refresh_status"] == "failed"
    assert status["source_change_types"] == ["court_snapshot"]


@pytest.mark.asyncio
async def test_failed_initial_summary_refresh_requeues_same_court_snapshot(monkeypatch):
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
    local_messages: list[dict] = []

    def capture_local_worker(*, message: dict, action: str, target):
        local_messages.append({"message": message, "action": action, "target": target})

    service.settings = LegalVerticalSettings(matter_ai_summary_local_worker_enabled=True)
    monkeypatch.setattr(service, "_start_local_summary_worker", capture_local_worker)

    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=confirmed.matter_id,
        generated_by="user-2",
    )

    assert refresh["refresh_status"] == "queued"
    assert refresh["refresh_mode"] == "initial_retry_required"
    assert refresh["summary_id"] == failed["summary_id"]
    assert local_messages[0]["action"] == "generate"
    assert local_messages[0]["message"]["source_snapshot_id"] == preview.snapshot_id
    assert local_messages[0]["target"] == service.process_matter_ai_summary_message


def test_terminal_failed_summary_is_not_overwritten_by_late_worker_completion():
    service, *_ = build_service()
    summary, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id="matter-1",
        source_snapshot_id="snapshot-1",
        summary_source_hash="source-hash",
        generated_by="user-1",
        summary_input_hash="summary-input-hash",
        source_manifest={},
    )
    service.matter_ai_summary_repository.mark_failed(
        business_id="business-1",
        summary_id=summary["summary_id"],
        failure_reason="superseded_by_court_refresh",
    )

    completed = service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=summary["summary_id"],
        summary_sections={"case_overview": "late result"},
        research_results={},
        warnings=[],
        model_metadata={},
    )
    stored = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=summary["summary_id"],
    )

    assert completed is None
    assert stored["status"] == "failed"
    assert stored["summary_sections"] == {}
    assert stored["failure_reason"] == "superseded_by_court_refresh"


def test_terminal_completed_summary_is_not_overwritten_by_late_worker_failure():
    service, *_ = build_service()
    summary, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id="matter-1",
        source_snapshot_id="snapshot-1",
        summary_source_hash="source-hash",
        generated_by="user-1",
        summary_input_hash="summary-input-hash",
        source_manifest={},
    )
    service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=summary["summary_id"],
        summary_sections={"case_overview": "stored result"},
        research_results={},
        warnings=[],
        model_metadata={},
    )

    failed = service.matter_ai_summary_repository.mark_failed(
        business_id="business-1",
        summary_id=summary["summary_id"],
        failure_reason="late duplicate worker failure",
    )
    stored = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=summary["summary_id"],
    )

    assert failed is None
    assert stored["status"] == "completed"
    assert stored["summary_sections"] == {"case_overview": "stored result"}
    assert stored["failure_reason"] is None


def test_matter_ai_summary_source_hash_ignores_provider_audit_timestamps():
    service, *_ = build_service()
    payload_a = {
        "matter": {"cnr_number": "DLHC010001232026", "title": "A v B"},
        "source_index": {
            "matter:cnr_number": {
                "raw_value_excerpt": "DLHC010001232026",
                "checked_at": "2026-05-22T10:00:00Z",
                "provider_request_id": "request-a",
                "snapshot_id": "snapshot-a",
            }
        },
    }
    payload_b = {
        "matter": {"cnr_number": "DLHC010001232026", "title": "A v B"},
        "source_index": {
            "matter:cnr_number": {
                "raw_value_excerpt": "DLHC010001232026",
                "checked_at": "2026-05-22T11:00:00Z",
                "provider_request_id": "request-b",
                "snapshot_id": "snapshot-b",
            }
        },
    }

    assert service.matter_ai_summary_repository.summary_source_hash_for_payload(
        payload_a
    ) == service.matter_ai_summary_repository.summary_source_hash_for_payload(payload_b)


def test_source_hash_change_marks_previous_summary_stale_and_links_supersession():
    service, *_ = build_service()
    payload_a = _normalized_payload("DLHC010001232026", title="Original Matter")
    payload_b = _normalized_payload("DLHC010001232026", title="Refreshed Matter")
    summary_a, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id="matter-1",
        source_snapshot_id="snapshot-a",
        summary_source_hash=service.matter_ai_summary_repository.summary_source_hash_for_payload(payload_a),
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


@pytest.mark.asyncio
async def test_initial_summary_generation_retries_schema_failure_before_marking_failed():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.context_engine_adapter = _InvalidThenSummaryContextEngineAdapter()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo",
        matter_ai_summary_ce_schema_retry_attempts=1,
    )
    service.matter_ai_summary_transport = transport

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        ConfirmLegalMatterImportRequest(snapshot_id=preview.snapshot_id, client_role="petitioner"),
        generated_by="user-1",
    )

    assert confirmed.matter_id
    assert transport.messages
    completed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert completed["status"] == "completed"
    assert completed["summary_sections"]["case_overview"] == "Recovered summary after schema retry."
    assert completed["model_metadata"]["schema_retry_count"] == 1
    assert completed["model_metadata"]["schema_attempts"][0]["structured_status"] == "failed"
    assert len(service.context_engine_adapter.calls) == 2
    assert service.context_engine_adapter.calls[1]["request_id"].endswith(":schema-retry-1")


def test_ce_summary_parser_uses_returned_research_artifact_outputs():
    service, *_ = build_service()

    parsed = service._matter_ai_summary_from_ce_response(
        {
            "structured_data": {
                "status": "completed",
                "matter_ai_summary": {
                    "summary_sections": {"case_overview": "Stable overview"},
                    "warnings": [],
                    "model_metadata": {},
                },
                "artifact_outputs": {
                    "research_results": {
                        "key_precedents": [{"title": "A v B", "document_id": "ik-1"}],
                        "source_quality_summary": {"manual_verification_needed": False},
                    }
                },
            },
            "model_name": "gpt-4.1-mini",
            "token_usage": {"total": 123},
        },
    )

    assert parsed["summary_sections"]["case_overview"] == "Stable overview"
    assert parsed["research_results"]["key_precedents"][0]["document_id"] == "ik-1"


def test_ce_summary_parser_moves_unsourced_risk_flags_to_attention_points():
    service, *_ = build_service()

    parsed = service._matter_ai_summary_from_ce_response(
        {
            "structured_data": {
                "status": "completed",
                "matter_ai_summary": {
                    "summary_sections": {
                        "case_overview": "Stable overview",
                        "risk_flags": [
                            {
                                "label": "Court direction risk",
                                "detail": "Latest hearing directs filing stay extension.",
                                "severity": "medium",
                                "source_refs": ["business_on_date:2026-05-14:abc"],
                            },
                            {
                                "label": "Missing evidence",
                                "detail": "Substantive charge-sheet evidence is not present in the import packet.",
                                "severity": "cannot_determine",
                                "source_refs": [],
                            },
                        ],
                        "lawyer_attention_points": ["Check next listing."],
                    },
                    "warnings": [],
                },
            },
            "model_name": "gpt-4.1-mini",
        },
    )

    sections = parsed["summary_sections"]
    assert sections["risk_flags"] == [
        {
            "label": "Court direction risk",
            "detail": "Latest hearing directs filing stay extension.",
            "severity": "medium",
            "source_refs": ["business_on_date:2026-05-14:abc"],
        }
    ]
    assert any("Substantive charge-sheet evidence" in point for point in sections["lawyer_attention_points"])
    assert parsed["warnings"][0]["code"] == "LEGAL_SUMMARY_UNSOURCED_RISK_MOVED"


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
    assert brief["source_ref_guide"]["core_refs"][0]["ref"] == "matter:case_type_full"
    assert brief["source_ref_guide"]["timeline_refs"][0]["ref"].startswith("event-")
    assert brief["procedural_posture"]["latest_recorded_timeline_event"]["title"] == "Timeline event 199"
    assert brief["procedural_posture"]["last_completed_timeline_event"]["title"] == "Timeline event 195"
    assert brief["procedural_posture"]["latest_order"]["title"] == "Order 49"
    assert "Timeline event 100" not in serialized
    assert "Order 25" not in serialized
    assert "recent_orders" in brief["truncated_sections"]
    assert "timeline_highlights" in brief["truncated_sections"]


def test_build_matter_ai_summary_brief_separates_future_listing_from_completed_hearing():
    service, *_ = build_service()
    service.settings = LegalVerticalSettings(matter_ai_summary_matter_brief_max_chars=8000)
    matter = {
        "matter_id": "matter-1",
        "title": "Alpha v Beta",
        "cnr_number": "DLHC010001232026",
        "court_name": "Delhi High Court",
        "next_date": "2099-09-15",
        "last_hearing_date": "2000-01-10",
    }
    payload = _normalized_payload("DLHC010001232026", title="Alpha v Beta")
    payload["timeline_events"] = [
        {
            "event_date": "2000-01-10",
            "event_type": "hearing",
            "title": "Last completed hearing",
            "business_text": "Arguments heard in part.",
            "source_ref": "event-completed",
        },
        {
            "event_date": "2099-09-15",
            "event_type": "hearing",
            "title": "Future listing",
            "business_text": "Matter listed for further arguments.",
            "next_purpose": "Further arguments",
            "source_ref": "event-future",
        },
    ]

    brief = service._build_matter_ai_summary_brief(matter=matter, normalized_payload=payload)
    posture = brief["procedural_posture"]

    assert posture["next_date"] == "2099-09-15"
    assert posture["last_hearing_date"] == "2000-01-10"
    assert "date_interpretation_rule" not in posture
    assert "as_of_date" in posture
    assert posture["last_completed_timeline_event"]["title"] == "Last completed hearing"
    assert posture["last_completed_timeline_event"]["temporal_position"] == "completed_or_today"
    assert posture["next_listed_timeline_event"]["title"] == "Future listing"
    assert posture["next_listed_timeline_event"]["date_role"] == "listed_date_not_yet_heard"
    assert posture["latest_recorded_timeline_event"]["title"] == "Future listing"
    assert brief["timeline_highlights"][-1]["temporal_position"] == "upcoming"


def test_temporal_guard_replaces_future_listing_described_as_hearing_held():
    sections = {
        "case_overview": (
            "The matter is pending, with the latest hearing held on 15 September 2099 "
            "and the next scheduled for the same date."
        ),
        "current_status": "Next listing is 2099-09-15 for FRESH MATTERS and IAS.",
        "risk_flags": [],
    }
    matter_facts = {
        "title": "Sporta Technologies Pvt. Ltd. vs Naveen Singh Dhami",
        "court_name": "Delhi High Court",
        "status": "active",
        "current_purpose": "FRESH MATTERS and IAS",
        "last_hearing_date": "2026-05-11",
        "next_date": "2099-09-15",
    }

    guarded, warnings = LegalMatterSummaryTemporalGuard().apply(
        summary_sections=sections,
        matter_facts=matter_facts,
    )

    assert guarded["case_overview"] == (
        "Sporta Technologies Pvt. Ltd. vs Naveen Singh Dhami is before Delhi High Court "
        "with court status active. Last completed hearing: 2026-05-11. "
        "Next listing: 2099-09-15 for FRESH MATTERS and IAS."
    )
    assert guarded["current_status"] == sections["current_status"]
    assert warnings == [
        {
            "code": "LEGAL_SUMMARY_TEMPORAL_GUARD_APPLIED",
            "field": "case_overview",
            "message": (
                "Summary text that treated a future listing as an already-held hearing was replaced "
                "with source-backed court dates."
            ),
            "source_refs": ["matter:next_date", "matter:last_hearing_date", "matter:current_purpose"],
        }
    ]


def test_temporal_guard_replaces_overdue_listing_described_as_upcoming():
    sections = {
        "case_overview": (
            "The case is currently at the arguments stage with the last hearing held on "
            "March 25, 2026, and the next scheduled for May 7, 2026."
        ),
        "current_status": "Next listing is 2026-05-07 for Arguments.",
        "lawyer_attention_points": [
            (
                "Review the latest hearing transcripts and orders from March 25, 2026, "
                "and prepare for the upcoming arguments on May 7, 2026."
            ),
            {"detail": "Check whether pleadings are complete."},
        ],
    }
    matter_facts = {
        "title": "Huzefa Fakhri Sitabkhan vs ICICI Bank Limited",
        "court_name": "NCLT - National Company Law Tribunal, New Delhi Bench",
        "status": "active",
        "current_purpose": "Arguments",
        "last_hearing_date": "2026-03-25",
        "next_date": "2026-05-07",
    }

    guarded, warnings = LegalMatterSummaryTemporalGuard().apply(
        summary_sections=sections,
        matter_facts=matter_facts,
    )

    for text in (
        guarded["case_overview"],
        guarded["current_status"],
        guarded["lawyer_attention_points"][0],
    ):
        assert "upcoming arguments on May 7, 2026" not in text
        assert "next scheduled for May 7, 2026" not in text
        assert "already past" in text
        assert "verify the latest cause list or registry update" in text.lower()
    assert guarded["lawyer_attention_points"][1] == sections["lawyer_attention_points"][1]
    assert {warning["field"] for warning in warnings} == {
        "case_overview",
        "current_status",
        "lawyer_attention_points[0]",
    }
    assert all(warning["code"] == "LEGAL_SUMMARY_OVERDUE_LISTING_GUARD_APPLIED" for warning in warnings)


def test_temporal_guard_replaces_overdue_court_date_label():
    sections = {
        "current_status": "The next court date is July 4, 2000 for Fresh Matters and IAs.",
        "case_overview": "Matter is active.",
    }
    matter_facts = {
        "title": "Fmc Corporation vs Natco Pharma Limited",
        "court_name": "High Court of Delhi, Delhi",
        "status": "active",
        "current_purpose": "Fresh Matters and IAs",
        "last_hearing_date": "2000-04-15",
        "next_date": "2000-07-04",
    }

    guarded, warnings = LegalMatterSummaryTemporalGuard().apply(
        summary_sections=sections,
        matter_facts=matter_facts,
    )

    assert "next court date" not in guarded["current_status"].lower()
    assert "Provider-reported listed date: 2000-07-04 for Fresh Matters and IAs." in guarded["current_status"]
    assert "already past" in guarded["current_status"]
    assert warnings[0]["field"] == "current_status"
    assert warnings[0]["code"] == "LEGAL_SUMMARY_OVERDUE_LISTING_GUARD_APPLIED"


def test_temporal_guard_replaces_past_source_listing_described_as_upcoming():
    sections = {
        "key_issues": [
            {
                "label": (
                    "Pending document submissions and upcoming listing for admission-denial and marking "
                    "of exhibits"
                ),
                "text": (
                    "Pending document submissions and upcoming listing for admission-denial and marking "
                    "of exhibits. Next listing is scheduled for 07.08.2024. Orders dated 23.04.2024 "
                    "and 03.05.2024 confirm the listing."
                ),
                "change_reason": (
                    "Orders dated 23.04.2024 and 03.05.2024 confirm pending document submissions "
                    "and next listing date for admission-denial and marking of exhibits."
                ),
                "source_refs": ["orders:2024-04-23:abc"],
            }
        ],
    }
    matter_facts = {
        "title": "Fmc Corporation vs Natco Pharma Limited",
        "court_name": "High Court of Delhi, Delhi",
        "status": "active",
        "current_purpose": "Fresh Matters and IAs",
        "last_hearing_date": "2025-07-04",
        "next_date": "2025-07-04",
    }

    guarded, warnings = LegalMatterSummaryTemporalGuard().apply(
        summary_sections=sections,
        matter_facts=matter_facts,
    )

    guarded_item = guarded["key_issues"][0]
    guarded_label = guarded_item["label"]
    assert "upcoming listing" not in guarded_label.lower()
    assert guarded_label == "Past listing found in older source"
    guarded_text = guarded["key_issues"][0]["text"]
    assert "upcoming listing" not in guarded_text.lower()
    assert "Checked court material mentions listed date 2024-08-07." in guarded_text
    assert "do not treat it as the current listing" in guarded_text
    assert guarded_item["change_reason"] == ""
    assert len(warnings) == 1
    assert warnings[0]["field"] == "key_issues[0]"
    assert warnings[0]["code"] == "LEGAL_SUMMARY_PAST_SOURCE_LISTING_GUARD_APPLIED"


def test_temporal_guard_replaces_past_source_listing_even_without_current_next_date():
    sections = {
        "lawyer_attention_points": [
            {
                "label": "Monitor upcoming listing",
                "detail": "Next listing is scheduled for 07.08.2024 for admission-denial.",
                "source_refs": ["orders:2024-05-03:def"],
            }
        ],
    }
    matter_facts = {
        "title": "Fmc Corporation vs Natco Pharma Limited",
        "court_name": "High Court of Delhi, Delhi",
        "status": "active",
        "current_purpose": "Fresh Matters and IAs",
        "last_hearing_date": "2025-07-04",
        "next_date": None,
    }

    guarded, warnings = LegalMatterSummaryTemporalGuard().apply(
        summary_sections=sections,
        matter_facts=matter_facts,
    )

    guarded_item = guarded["lawyer_attention_points"][0]
    assert guarded_item["label"] == "Past listing found in older source"
    assert "Checked court material mentions listed date 2024-08-07." in guarded_item["text"]
    assert guarded_item["detail"] == guarded_item["text"]
    assert len(warnings) == 1
    assert warnings[0]["field"] == "lawyer_attention_points[0]"


def test_matter_intelligence_display_applies_temporal_guard_to_existing_summary():
    service, *_ = build_service()
    summary = {
        "summary_id": "summary-1",
        "matter_id": "matter-1",
        "completed_at": "2026-05-27T00:00:00Z",
        "generation_mode": "enrichment",
        "refresh_reason": "summary_enrichment",
        "summary_sections": {
            "current_status": "Next listing is 2099-09-15 for FRESH MATTERS and IAS.",
            "case_overview": (
                "The matter is pending, with the latest hearing held on 15 September 2099 "
                "and the next scheduled for the same date."
            ),
        },
        "source_manifest": {},
        "warnings": [],
    }
    matter = {
        "title": "Sporta Technologies Pvt. Ltd. vs Naveen Singh Dhami",
        "court_name": "Delhi High Court",
        "status": "active",
        "current_purpose": "FRESH MATTERS and IAS",
        "last_hearing_date": "2026-05-11",
        "next_date": "2099-09-15",
    }

    brief = service._matter_intelligence_brief(summary, matter=matter)

    assert "latest hearing held on 15 September 2099" not in (brief.case_overview or "")
    assert brief.case_overview == (
        "Sporta Technologies Pvt. Ltd. vs Naveen Singh Dhami is before Delhi High Court "
        "with court status active. Last completed hearing: 2026-05-11. "
        "Next listing: 2099-09-15 for FRESH MATTERS and IAS."
    )
    assert any(warning["code"] == "LEGAL_SUMMARY_TEMPORAL_GUARD_APPLIED" for warning in brief.warnings)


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
                },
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
            "registry_status": [
                {
                    "registry_status_type": "refiled_reported",
                    "value": "YES",
                    "status_date": "2026-01-20",
                    "source_text": "YES",
                    "source_ref": "registry-status-1",
                }
            ],
            "criminal_context": {"record": {"firNumber": "123/2024"}, "source_ref": "fir-1"},
            "connected_matters": [
                {
                    "relationship": "parent",
                    "case_number": "CS 13/2026",
                    "filing_number": "F 13/2026",
                    "case_type": "Company Petition",
                    "source_ref": "linked-1",
                }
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
        },
    )

    brief = service._build_matter_ai_summary_brief(matter=matter, normalized_payload=payload)

    assert "schema_version" not in brief
    assert brief["truncated"] is False
    assert brief["matter"]["case_number"] == "CS 12/2026"
    assert brief["matter"]["respondent_advocates"] == ["Counsel B"]
    assert brief["procedural_posture"]["latest_order"]["document_id"] == "doc-order-1"
    provider_evidence = brief["provider_evidence"]
    assert provider_evidence["legal_provisions"][0]["provision_reference"] == "Section 5"
    assert provider_evidence["applications"][0]["classification"] == "interim_relief"
    assert provider_evidence["process_events"][0]["service_outcome"] == "served"
    assert provider_evidence["registry_defects"][0]["record"]["defect"] == "Court fee deficit"
    assert provider_evidence["registry_status"][0]["registry_status_type"] == "refiled_reported"
    assert provider_evidence["registry_status"][0]["status_date"] == "2026-01-20"
    assert provider_evidence["connected_matters"][0]["filing_number"] == "F 13/2026"
    assert provider_evidence["lower_court_context"][0]["case_number"] == "TC 1/2025"
    assert provider_evidence["provider_analysis"][0]["trust_state"] == "provider_ai_needs_review"
    reference_context = provider_evidence["legal_intelligence"]["reference_context"]
    assert any(item["raw_text"] == "IA 1/2026" for item in reference_context["resolutions"])
    assert any(item["reference_type"] == "statute" for item in reference_context["resolutions"])
    assert brief["source_quality"]["archetype"]["primary"] == "civil"
    assert brief["source_quality"]["warnings"][0]["check_id"] == "ia_count_consistent"


def test_build_matter_ai_summary_brief_promotes_application_posture_for_ia_heavy_matters():
    service, *_ = build_service()
    service.settings = LegalVerticalSettings(matter_ai_summary_matter_brief_max_chars=12000)
    matter = {
        "matter_id": "matter-nclt-1",
        "title": "Applicant v Bank",
        "status": "active",
        "court_stage": "Further Consideration",
        "current_purpose": "Further Consideration",
        "next_date": "2026-05-07",
        "last_hearing_date": "2026-03-25",
    }
    payload = _normalized_payload("NCLTDL0089582019", title="Applicant v Bank")
    payload["applications"] = [
        {
            "ia_number": "IA (Liq.) Progress Report/337/ND/2026",
            "particular": "IA (Liq.) Progress Report",
            "filed_by": "Applicant",
            "filing_date": "2026-04-29",
            "registration_date": "2026-04-30",
            "status": "Disposed",
            "action_type": "Disposed of",
            "source_ref": "courtCaseData.interlocutoryApplications[0]",
        },
        {
            "ia_number": "IA(I.B.C)/2082/ND/2026",
            "particular": "Interlocutory Application (I.B.C)",
            "filed_by": "Orissa Alloy Steel Private Limited",
            "filing_date": "2026-05-07",
            "registration_date": "2026-05-11",
            "status": "Pending",
            "respondent": "Century Infra Limited",
            "source_ref": "courtCaseData.interlocutoryApplications[1]",
        },
    ]

    brief = service._build_matter_ai_summary_brief(matter=matter, normalized_payload=payload)

    posture = brief["procedural_posture"]["application_posture"]
    assert posture["applications_total"] == 2
    assert posture["pending_applications_total"] == 1
    assert posture["latest_pending_or_recent_application"]["ia_number"] == "IA(I.B.C)/2082/ND/2026"
    assert posture["latest_pending_or_recent_application"]["source_ref"] == (
        "courtCaseData.interlocutoryApplications[1]"
    )
    assert brief["provider_evidence"]["applications"][0]["source_ref"] == (
        "courtCaseData.interlocutoryApplications[0]"
    )


def test_current_status_projector_includes_latest_pending_application_after_last_hearing():
    projector = LegalMatterCurrentStatusProjector()
    payload = {
        "court_record_facts": {
            "status": "active",
            "current_purpose": "Further Consideration",
            "next_date": "2026-05-07",
            "last_hearing_date": "2026-03-25",
        },
        "source_index": {
            "matter:status": {},
            "matter:last_hearing_date": {},
            "matter:next_date": {},
            "matter:current_purpose": {},
        },
        "applications": [
            {
                "ia_number": "IA (Liq.) Progress Report/337/ND/2026",
                "filing_date": "2026-04-29",
                "registration_date": "2026-04-30",
                "status": "Disposed",
                "action_type": "Disposed of",
                "source_ref": "courtCaseData.interlocutoryApplications[0]",
            },
            {
                "ia_number": "IA(I.B.C)/2082/ND/2026",
                "particular": "Interlocutory Application (I.B.C)",
                "filed_by": "Orissa Alloy Steel Private Limited",
                "filing_date": "2026-05-07",
                "registration_date": "2026-05-11",
                "status": "Pending",
                "respondent": "Century Infra Limited",
                "source_ref": "courtCaseData.interlocutoryApplications[1]",
            },
        ],
    }

    operation = projector.project_from_normalized_snapshot(matter={}, normalized_payload=payload)

    assert operation is not None
    value = operation["value"]
    assert "Provider-reported listed date: 2026-05-07 for Further Consideration" in value
    assert "Applications on record: 2; 1 pending" in value
    assert "IA(I.B.C)/2082/ND/2026" in value
    assert "after the last completed hearing" in value
    assert "courtCaseData.interlocutoryApplications[1]" in operation["source_refs"]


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
            "criminal_context": {"record": {f"fir_key_{index}": "Criminal context value " * 20 for index in range(30)}},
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


def test_matter_source_packet_cap_does_not_trim_storage_manifest_state():
    now = datetime.now(timezone.utc).isoformat()
    matter = {
        "matter_id": "matter-1",
        "title": "Alpha v Beta",
        "linked_document_ids": [f"doc-{index}" for index in range(300)],
        "linked_document_links": [{"document_id": f"doc-{index}", "role": "evidence"} for index in range(300)],
        "updated_at": now,
    }
    documents = [
        {
            "document_id": f"doc-{index}",
            "filename": f"Document {index}.pdf",
            "status": "completed",
            "chunks_count": 1,
            "content_sha256": f"doc-{index}-content",
            "updated_at": now,
        }
        for index in range(300)
    ]
    base_summary = {
        "summary_id": "summary-1",
        "completed_at": now,
        "summary_sections": {"key_issues": ["Maintainability"]},
        "research_results": {},
        "source_manifest": {
            "court_snapshot": None,
            "documents": [],
            "notes": [],
        },
    }

    builder = MatterSourcePacketBuilder(max_chars=14000)
    packet, source_manifest, source_delta, covered_manifest = builder.build_with_state(
        matter=matter,
        base_summary=base_summary,
        ledger_entries=[],
        documents=documents,
    )

    assert len(json.dumps(packet, sort_keys=True, separators=(",", ":"), default=str)) <= 14000
    assert packet["truncated"] is True
    assert len(packet["source_delta"]["documents"]) < len(source_delta["documents"])
    assert len(source_manifest["documents"]) == 300
    assert len(source_delta["documents"]) == 300
    assert len(covered_manifest["documents"]) == len(packet["source_delta"]["documents"])
    assert covered_manifest["truncated_for_prompt"] is True


def test_matter_source_packet_includes_reference_context_when_supplied():
    now = datetime.now(timezone.utc).isoformat()
    matter = {
        "matter_id": "matter-1",
        "title": "Alpha v Beta",
        "current_purpose": "CALL WITH IAS",
        "updated_at": now,
    }
    base_summary = {
        "summary_id": "summary-1",
        "completed_at": now,
        "summary_sections": {"key_issues": ["Maintainability"]},
        "research_results": {},
        "source_manifest": _source_manifest(),
    }

    def reference_context_builder(*, matter, source_delta):
        return {
            "resolutions": [
                {
                    "raw_text": "call with IAs",
                    "normalized_label": "call with IAs",
                    "reference_type": "procedural_term",
                    "resolution_status": "resolved",
                    "confidence": "high",
                    "source_refs": [],
                    "examined_fields": ["matter.current_purpose"],
                    "lawyer_safe_explanation": "Listed with IAs; IA relief is not identified by this phrase alone.",
                }
            ],
            "ambiguities": [],
        }

    packet, _manifest, _source_delta, _covered_manifest = MatterSourcePacketBuilder(
        reference_context_builder=reference_context_builder,
    ).build_with_state(
        matter=matter,
        base_summary=base_summary,
        ledger_entries=[],
        documents=[],
    )

    assert packet["reference_context"]["resolutions"][0]["raw_text"] == "call with IAs"


def test_current_status_projector_uses_reference_context_without_over_expanding_ia():
    operation = LegalMatterCurrentStatusProjector().project(
        matter={"status": "pending", "next_date": "2026-06-18", "current_purpose": "CALL WITH IAS"},
        matter_source_packet={
            "source_delta": {
                "court_snapshot_changes": [
                    {
                        "source_refs": [{"type": "court_snapshot", "source_id": "snap-1"}],
                        "change_signals": [],
                    }
                ]
            },
            "reference_context": {
                "ambiguities": [
                    {
                        "raw_text": "call with IAs",
                        "reference_type": "procedural_term",
                        "safe_handling": "Do not infer IA relief.",
                    }
                ]
            },
        },
    )

    assert operation is not None
    assert "CALL WITH IAS" in operation["value"]
    assert "verify IA papers before naming relief" in operation["value"]


def test_current_status_projector_marks_past_listed_date_without_calling_it_next():
    operation = LegalMatterCurrentStatusProjector().project(
        matter={"status": "active", "next_date": "2000-07-04", "current_purpose": "Fresh Matters and IAs"},
        matter_source_packet={
            "source_delta": {
                "court_snapshot_changes": [
                    {
                        "source_refs": [{"type": "court_snapshot", "source_id": "snap-1"}],
                        "change_signals": [],
                    }
                ]
            }
        },
    )

    assert operation is not None
    value = operation["value"]
    assert "Provider-reported listed date: 2000-07-04 for Fresh Matters and IAs." in value
    assert "already past" in value
    assert "Next listing" not in value


def test_enrichment_summary_input_hash_is_stable_across_delta_id_ordering():
    first = enrichment_summary_input_hash(
        base_summary_id="summary-1",
        source_delta_hash="delta-hash",
        delta_document_ids=["doc-2", "doc-1", "doc-1"],
        delta_note_ids=["note-2", "note-1"],
        delta_court_snapshot_ids=["snap-1"],
    )
    second = enrichment_summary_input_hash(
        base_summary_id="summary-1",
        source_delta_hash="delta-hash",
        delta_document_ids=["doc-1", "doc-2"],
        delta_note_ids=["note-1", "note-2"],
        delta_court_snapshot_ids=["snap-1"],
    )

    assert first == second


def test_summary_refresh_without_delta_returns_no_new_sources():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])

    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    assert refresh["refresh_status"] == "no_new_sources"
    assert refresh["latest_summary_id"] == base_summary["summary_id"]
    assert service.repository.find_by_id("business-1", matter["matter_id"])["pending_brief_source_delta_count"] == 0


def test_source_packet_ignores_historical_court_snapshots_for_delta():
    builder = MatterSourcePacketBuilder()
    completed_at = datetime(2026, 5, 25, 17, 16, 40, tzinfo=timezone.utc)
    matter = {
        "matter_id": "matter-1",
        "title": "Alpha v Beta",
        "created_at": datetime(2026, 5, 23, tzinfo=timezone.utc),
    }
    latest_snapshot = {
        "source_type": "court_snapshot",
        "source_id": "snap-current",
        "source_hash": "hash-current",
        "title": "Court source snapshot",
        "linked_at": datetime(2026, 5, 25, 17, 15, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 5, 25, 17, 15, tzinfo=timezone.utc),
    }
    historical_snapshot = {
        "source_type": "court_snapshot",
        "source_id": "snap-old",
        "source_hash": "hash-old",
        "title": "Previous court source snapshot",
        "linked_at": datetime(2026, 5, 23, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 5, 23, tzinfo=timezone.utc),
    }
    base_summary = {
        "summary_id": "summary-1",
        "completed_at": completed_at,
        "summary_sections": {},
        "research_results": {},
        "source_manifest": {
            "court_snapshot": {
                "source_id": "snap-current",
                "source_hash": "hash-current",
                "linked_at": datetime(2026, 5, 25, 17, 15, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 5, 25, 17, 15, tzinfo=timezone.utc),
                "title": "Court source snapshot",
            },
            "documents": [],
            "notes": [],
        },
    }

    _packet, _manifest, source_delta, _covered_manifest = builder.build_with_state(
        matter=matter,
        base_summary=base_summary,
        ledger_entries=[historical_snapshot, latest_snapshot],
        documents=[],
    )

    assert source_delta["court_snapshot_changes"] == []


def test_source_packet_ignores_same_hash_court_snapshot_refresh():
    builder = MatterSourcePacketBuilder()
    completed_at = datetime(2026, 5, 25, 17, 16, 40, tzinfo=timezone.utc)
    matter = {
        "matter_id": "matter-1",
        "title": "Alpha v Beta",
        "created_at": datetime(2026, 5, 23, tzinfo=timezone.utc),
    }
    refreshed_snapshot = {
        "source_type": "court_snapshot",
        "source_id": "snap-refresh-no-change",
        "source_hash": "same-court-hash",
        "title": "Court refresh snapshot",
        "linked_at": datetime(2026, 5, 25, 18, 40, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 5, 25, 18, 40, tzinfo=timezone.utc),
    }
    base_summary = {
        "summary_id": "summary-1",
        "completed_at": completed_at,
        "summary_sections": {},
        "research_results": {},
        "source_manifest": {
            "court_snapshot": {
                "source_id": "snap-original",
                "source_hash": "same-court-hash",
                "linked_at": datetime(2026, 5, 25, 17, 15, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 5, 25, 17, 15, tzinfo=timezone.utc),
                "title": "Court source snapshot",
            },
            "documents": [],
            "notes": [],
        },
    }

    _packet, _manifest, source_delta, _covered_manifest = builder.build_with_state(
        matter=matter,
        base_summary=base_summary,
        ledger_entries=[refreshed_snapshot],
        documents=[],
    )

    assert source_delta["court_snapshot_changes"] == []
    assert source_delta["removed_sources"] == []


def test_source_packet_ignores_summary_ineligible_court_refresh_even_with_new_snapshot_hash():
    builder = MatterSourcePacketBuilder()
    completed_at = datetime(2026, 5, 25, 17, 16, 40, tzinfo=timezone.utc)
    matter = {
        "matter_id": "matter-1",
        "title": "Alpha v Beta",
        "created_at": datetime(2026, 5, 23, tzinfo=timezone.utc),
    }
    refreshed_snapshot = {
        "source_type": "court_snapshot",
        "source_id": "snap-refresh-no-change",
        "source_hash": "new-provider-shape-hash",
        "title": "Court refresh snapshot",
        "linked_at": datetime(2026, 5, 25, 18, 40, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 5, 25, 18, 40, tzinfo=timezone.utc),
        "metadata": {
            "refresh_reason": "court_refresh",
            "refresh_changed": False,
            "matter_state_changed": False,
            "brief_refresh_eligible": False,
            "summary_relevant_signals": [],
        },
    }
    base_summary = {
        "summary_id": "summary-1",
        "completed_at": completed_at,
        "summary_sections": {},
        "research_results": {},
        "source_manifest": {
            "court_snapshot": {
                "source_id": "snap-original",
                "source_hash": "old-summary-hash",
                "linked_at": datetime(2026, 5, 25, 17, 15, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 5, 25, 17, 15, tzinfo=timezone.utc),
                "title": "Court source snapshot",
            },
            "documents": [],
            "notes": [],
        },
    }

    _packet, source_manifest, source_delta, _covered_manifest = builder.build_with_state(
        matter=matter,
        base_summary=base_summary,
        ledger_entries=[refreshed_snapshot],
        documents=[],
    )

    assert source_manifest["court_snapshot"]["source_id"] == "snap-refresh-no-change"
    assert source_manifest["court_snapshot"]["brief_refresh_eligible"] is False
    assert source_delta["court_snapshot_changes"] == []
    assert source_delta["removed_sources"] == []


def test_source_packet_uses_source_ledger_court_snapshot_over_import_fallback():
    builder = MatterSourcePacketBuilder()
    completed_at = datetime(2026, 5, 25, 17, 16, 40, tzinfo=timezone.utc)
    matter = {
        "matter_id": "matter-1",
        "title": "Alpha v Beta",
        "import_snapshot_id": "snap-import-old",
        "summary_source_hash": "old-import-hash",
        "last_refresh_snapshot_id": "snap-refresh-current",
        "last_synced_at": datetime(2026, 5, 25, 18, 55, tzinfo=timezone.utc),
        "created_at": datetime(2026, 5, 23, tzinfo=timezone.utc),
    }
    refreshed_snapshot = {
        "source_type": "court_snapshot",
        "source_id": "snap-refresh-current",
        "source_hash": "new-provider-shape-hash",
        "title": "Court refresh snapshot",
        "linked_at": datetime(2026, 5, 25, 18, 40, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 5, 25, 18, 40, tzinfo=timezone.utc),
        "metadata": {
            "refresh_reason": "court_refresh",
            "refresh_changed": False,
            "matter_state_changed": False,
            "brief_refresh_eligible": False,
            "summary_relevant_signals": [],
        },
    }
    base_summary = {
        "summary_id": "summary-1",
        "completed_at": completed_at,
        "summary_sections": {},
        "research_results": {},
        "source_manifest": {
            "court_snapshot": {
                "source_id": "snap-import-old",
                "source_hash": "old-import-hash",
                "linked_at": datetime(2026, 5, 25, 17, 15, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 5, 25, 17, 15, tzinfo=timezone.utc),
                "title": "Court source snapshot",
            },
            "documents": [],
            "notes": [],
        },
    }

    _packet, source_manifest, source_delta, _covered_manifest = builder.build_with_state(
        matter=matter,
        base_summary=base_summary,
        ledger_entries=[refreshed_snapshot],
        documents=[],
    )

    assert source_manifest["court_snapshot"]["source_id"] == "snap-refresh-current"
    assert source_delta["court_snapshot_changes"] == []
    assert source_delta["removed_sources"] == []


def test_source_packet_treats_summary_eligible_court_refresh_as_delta():
    builder = MatterSourcePacketBuilder()
    completed_at = datetime(2026, 5, 25, 17, 16, 40, tzinfo=timezone.utc)
    matter = {
        "matter_id": "matter-1",
        "title": "Alpha v Beta",
        "created_at": datetime(2026, 5, 23, tzinfo=timezone.utc),
    }
    refreshed_snapshot = {
        "source_type": "court_snapshot",
        "source_id": "snap-refresh-changed",
        "source_hash": "new-summary-hash",
        "title": "Court refresh snapshot",
        "linked_at": datetime(2026, 5, 25, 18, 40, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 5, 25, 18, 40, tzinfo=timezone.utc),
        "metadata": {
            "refresh_reason": "court_refresh",
            "refresh_changed": True,
            "matter_state_changed": True,
            "brief_refresh_eligible": True,
            "summary_relevant_signals": [
                {
                    "change_id": "change-1",
                    "change_kind": "status_changed",
                    "severity": "critical",
                    "resolution_key": "status_changed:disposed",
                }
            ],
        },
    }
    base_summary = {
        "summary_id": "summary-1",
        "completed_at": completed_at,
        "summary_sections": {},
        "research_results": {},
        "source_manifest": {
            "court_snapshot": {
                "source_id": "snap-original",
                "source_hash": "old-summary-hash",
                "linked_at": datetime(2026, 5, 25, 17, 15, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 5, 25, 17, 15, tzinfo=timezone.utc),
                "title": "Court source snapshot",
            },
            "documents": [],
            "notes": [],
        },
    }

    _packet, source_manifest, source_delta, _covered_manifest = builder.build_with_state(
        matter=matter,
        base_summary=base_summary,
        ledger_entries=[refreshed_snapshot],
        documents=[],
    )

    assert source_manifest["court_snapshot"]["brief_refresh_eligible"] is True
    assert source_delta["court_snapshot_changes"][0]["snapshot_id"] == "snap-refresh-changed"
    assert source_delta["removed_sources"] == []


@pytest.mark.asyncio
async def test_ecourts_refresh_writes_court_snapshot_source_ledger_with_source_diff_metadata():
    service, *_ = build_service()
    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        ConfirmLegalMatterImportRequest(snapshot_id=preview.snapshot_id, client_role="petitioner"),
        generated_by="user-1",
    )

    refresh = await service.check_for_updates("business-1", confirmed.matter_id)
    entries = service.matter_source_ledger_repository.list_for_matter(
        business_id="business-1",
        matter_id=confirmed.matter_id,
    )
    refresh_entry = next(
        item for item in entries if item["source_type"] == "court_snapshot" and item["source_id"] == refresh.snapshot_id
    )

    assert refresh.changed is False
    assert refresh_entry["metadata"]["summary_relevant_signal_count"] == 0
    assert refresh_entry["metadata"]["source_diff_count"] == 0
    assert refresh_entry["metadata"]["review_signal_count"] == 0


def test_initial_summary_manifest_baselines_existing_notes_for_no_delta_refresh():
    service, *_ = build_service()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = FakeMatterAISummaryTransport()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Alpha v Beta",
            court_name="Delhi High Court",
            client_name="Alpha",
            notes="Imported from court data. Review all imported fields before relying on them.",
        ),
    )
    summary = service.request_matter_ai_summary_generation(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-1",
        normalized_payload=_normalized_payload("DLHC010001232026"),
        generated_by="user-1",
    )
    assert summary is not None
    completed = service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=summary["summary_id"],
        summary_sections={"case_overview": "Stable overview"},
        research_results={},
        warnings=[],
        model_metadata={},
        source_manifest=summary["source_manifest"],
    )

    assert completed["source_manifest"]["notes"][0]["source_id"] == f"matter:{matter['matter_id']}:notes"
    status = service.get_matter_ai_summary_status(business_id="business-1", matter_id=matter["matter_id"])

    assert status["source_delta_count"] == 0
    assert status["can_refresh"] is False


def test_repeated_enrichment_refresh_for_same_note_delta_replays_pending_row():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])

    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="New lawyer note after summary."),
    )
    first = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    second = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    assert first["refresh_status"] == "queued"
    assert second["refresh_status"] == "pending"
    assert second["summary_id"] == first["summary_id"]
    assert first["base_summary_id"] == base_summary["summary_id"]
    assert len(transport.messages) == 1


def test_court_refresh_summary_reuses_signal_ledger_metadata_for_manifest():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])
    normalized_payload = _normalized_payload("DLHC010001232026", title="Alpha v Beta refreshed")
    expected_source_hash = service.matter_ai_summary_repository.summary_source_hash_for_payload(normalized_payload)
    snapshot = snapshot_repository.create_snapshot(
        business_id="business-1",
        provider="ecourts_india",
        request_kind="case_refresh",
        provider_request_id="provider-refresh-1",
        request_hash="hash-refresh-1",
        raw_payload=None,
        normalized_payload=normalized_payload,
        warnings=[],
    )
    service.repository.update(
        "business-1",
        matter["matter_id"],
        {"last_refresh_snapshot_id": snapshot["snapshot_id"]},
    )
    service.matter_source_ledger_repository.upsert_entry(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_type="court_snapshot",
        source_id=snapshot["snapshot_id"],
        source_hash="ledger-signal-hash",
        title="Court refresh snapshot",
        metadata={
            "refresh_reason": "court_refresh",
            "summary_relevant_signal_count": 1,
            "highest_signal_severity": "critical",
            "summary_relevant_signals": [
                {
                    "change_id": "change-1",
                    "change_kind": "status_changed",
                    "severity": "critical",
                    "title": "Matter status changed",
                    "resolution_key": "status_changed:disposed",
                }
            ],
        },
    )

    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    summary = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=refresh["summary_id"],
    )
    ledger_entry = service.matter_source_ledger_repository.list_for_matter(
        business_id="business-1",
        matter_id=matter["matter_id"],
    )[0]

    assert refresh["refresh_mode"] == "court_refresh_required"
    assert refresh["refresh_status"] == "queued"
    assert refresh["source_delta_count"] == 1
    assert refresh["reviewable_source_delta_count"] == 1
    assert refresh["court_signal_count"] == 1
    assert summary["generation_mode"] == "court_refresh"
    assert summary["source_manifest"]["court_snapshot"]["source_hash"] == expected_source_hash
    assert summary["source_manifest"]["court_snapshot"]["summary_relevant_signal_keys"] == [
        "status_changed:disposed"
    ]
    assert ledger_entry["source_hash"] == expected_source_hash
    assert ledger_entry["metadata"]["summary_relevant_signals"][0]["change_id"] == "change-1"
    assert (
        service.matter_ai_summary_repository.find_by_id(
            business_id="business-1",
            summary_id=base_summary["summary_id"],
        )["status"]
        == "stale"
    )
    assert len(transport.messages) == 1


def test_court_refresh_summary_completion_clears_matter_delta_state():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.context_engine_adapter = _InvalidThenSummaryContextEngineAdapter()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo",
        matter_ai_summary_ce_schema_retry_attempts=1,
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    _completed_base_summary(service, matter["matter_id"])
    normalized_payload = _normalized_payload("DLHC010001232026", title="Alpha v Beta refreshed")
    snapshot = snapshot_repository.create_snapshot(
        business_id="business-1",
        provider="ecourts_india",
        request_kind="case_refresh",
        provider_request_id="provider-refresh-1",
        request_hash="hash-refresh-1",
        raw_payload=None,
        normalized_payload=normalized_payload,
        warnings=[],
    )
    service.repository.update(
        "business-1",
        matter["matter_id"],
        {"last_refresh_snapshot_id": snapshot["snapshot_id"]},
    )
    service.repository.mark_brief_source_delta(
        "business-1",
        matter["matter_id"],
        pending_count=3,
        status="refresh_available",
    )
    service.matter_source_ledger_repository.upsert_entry(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_type="court_snapshot",
        source_id=snapshot["snapshot_id"],
        source_hash="old-court-hash",
        title="Court refresh snapshot",
        metadata={
            "refresh_reason": "court_refresh",
            "summary_relevant_signal_count": 1,
            "summary_relevant_signals": [
                {
                    "change_id": "change-1",
                    "change_kind": "status_changed",
                    "resolution_key": "status_changed:disposed",
                }
            ],
        },
    )

    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    completed = service.process_matter_ai_summary_message(transport.messages[0]["message"])
    matter_after = service.repository.find_by_id("business-1", matter["matter_id"])
    status = service.get_matter_ai_summary_status(business_id="business-1", matter_id=matter["matter_id"])

    assert refresh["refresh_mode"] == "court_refresh_required"
    assert completed["status"] == "completed"
    assert completed["generation_mode"] == "court_refresh"
    assert matter_after["brief_source_status"] == "clean"
    assert matter_after["pending_brief_source_delta_count"] == 0
    assert status["can_refresh"] is False
    assert status["source_delta_count"] == 0


def test_linked_after_summary_document_queues_enrichment_for_delta_document_only():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])

    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    assert refresh["refresh_status"] == "queued"
    assert refresh["base_summary_id"] == base_summary["summary_id"]
    assert refresh["source_delta_summary"]["primary_change_type"] == "source_added"
    assert refresh["source_delta_summary"]["headline"] == "1 new source. Refresh before relying."
    assert len(transport.messages) == 1
    message = transport.messages[0]["message"]
    assert message["action"] == "enrich_legal_matter_ai_summary"
    assert message["base_summary_id"] == base_summary["summary_id"]
    assert message["delta_document_ids"] == ["doc-1"]
    assert message["delta_note_ids"] == []
    assert (
        service.repository.find_by_id("business-1", matter["matter_id"])["brief_source_status"]
        == "refresh_available"
    )


def test_source_recording_reuses_current_collection_for_delta_counter():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    matter = service.repository.update(
        "business-1",
        matter["matter_id"],
        {
            "linked_document_ids": ["doc-1"],
            "linked_document_links": [{"document_id": "doc-1", "role": "evidence"}],
        },
    )
    _completed_base_summary(service, matter["matter_id"])

    counts = {"timeline": 0, "actions": 0, "documents": 0, "ledger": 0}
    original_timeline = service.timeline_repository.list_by_matter
    original_actions = service.action_repository.list_by_matter
    original_documents = service.document_repository.find_by_ids
    original_ledger = service.matter_source_ledger_repository.list_for_matter

    def counted_timeline(*args, **kwargs):
        counts["timeline"] += 1
        return original_timeline(*args, **kwargs)

    def counted_actions(*args, **kwargs):
        counts["actions"] += 1
        return original_actions(*args, **kwargs)

    def counted_documents(*args, **kwargs):
        counts["documents"] += 1
        return original_documents(*args, **kwargs)

    def counted_ledger(*args, **kwargs):
        counts["ledger"] += 1
        return original_ledger(*args, **kwargs)

    service.timeline_repository.list_by_matter = counted_timeline
    service.action_repository.list_by_matter = counted_actions
    service.document_repository.find_by_ids = counted_documents
    service.matter_source_ledger_repository.list_for_matter = counted_ledger

    service._record_current_matter_sources(business_id="business-1", matter=matter)

    assert counts == {"timeline": 1, "actions": 1, "documents": 1, "ledger": 1}
    stored = service.repository.find_by_id("business-1", matter["matter_id"])
    assert stored["brief_source_status"] == "refresh_available"
    assert stored["pending_brief_source_delta_count"] == 1


def test_summary_status_reconciles_delta_and_updates_matter_counter():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    _completed_base_summary(service, matter["matter_id"])
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    service.repository.mark_brief_source_delta("business-1", matter["matter_id"], pending_count=0, status="clean")

    status = service.get_matter_ai_summary_status(business_id="business-1", matter_id=matter["matter_id"])
    stored = service.repository.find_by_id("business-1", matter["matter_id"])

    assert status["can_refresh"] is True
    assert status["source_delta_count"] == 1
    assert stored["pending_brief_source_delta_count"] == 1
    assert stored["brief_source_status"] == "refresh_available"


def test_note_delta_does_not_reinclude_previously_covered_document():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    matter = service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(documents=[_document_manifest_item("doc-1")]),
    )

    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="New lawyer note after document-backed summary."),
    )
    status = service.get_matter_ai_summary_status(business_id="business-1", matter_id=matter["matter_id"])
    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    assert status["source_delta_count"] == 1
    assert status["source_change_types"] == ["lawyer_note"]
    assert refresh["source_change_types"] == ["lawyer_note"]
    message = transport.messages[0]["message"]
    assert message["delta_document_ids"] == []
    assert message["delta_note_ids"] == [f"matter:{matter['matter_id']}:notes"]


def test_post_hearing_outcome_queues_brief_source_delta():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])

    hearing = service.log_hearing_outcome(
        "business-1",
        matter["matter_id"],
        LogLegalHearingOutcomeRequest(
            hearing_date="2026-05-04",
            outcome="Court directed respondent to file counter.",
            next_date="2026-05-20",
            directions=["File rejoinder"],
        ),
        created_by="user-1",
    )
    outcome_id = f"hearing_outcome:{hearing.timeline_event.event_id}"
    status = service.get_matter_ai_summary_status(business_id="business-1", matter_id=matter["matter_id"])
    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    assert status["source_change_types"] == ["hearing_outcome"]
    assert status["source_delta_summary"]["primary_change_type"] == "source_added"
    assert refresh["refresh_status"] == "queued"
    assert refresh["base_summary_id"] == base_summary["summary_id"]
    message = transport.messages[0]["message"]
    assert message["delta_hearing_outcome_ids"] == [outcome_id]
    assert message["delta_document_ids"] == []
    assert message["delta_note_ids"] == []


def test_source_ref_resolver_maps_matter_notes_alias_to_lawyer_note_source():
    resolver = MatterSourceRefResolver(
        allowed_refs=[{"type": "lawyer_note", "source_id": "matter:matter-1:notes", "label": "Matter notes"}]
    )

    assert resolver.canonicalize("matter:matter-1:notes") == {
        "type": "lawyer_note",
        "source_id": "matter:matter-1:notes",
        "label": "Matter notes",
        "url": "/matters/matter-1#notes",
    }
    assert resolver.canonicalize({"type": "matter", "source_id": "matter-1", "locator": "notes"}) == {
        "type": "lawyer_note",
        "source_id": "matter:matter-1:notes",
        "label": "Matter notes",
        "url": "/matters/matter-1#notes",
    }


def test_source_ref_resolver_maps_hearing_outcome_alias_to_source_packet_ref():
    resolver = MatterSourceRefResolver(
        allowed_refs=[
            {
                "type": "hearing_outcome",
                "source_id": "hearing_outcome:event-1",
                "label": "Hearing outcome",
            }
        ],
        require_allowed_refs=True,
    )

    assert resolver.canonicalize("hearing_outcome:event-1") == {
        "type": "hearing_outcome",
        "source_id": "hearing_outcome:event-1",
        "label": "Hearing outcome",
        "url": "/matters/timeline#event-1",
    }


def test_live_summary_patch_upsert_updates_existing_risk_without_duplicate():
    applier = LegalMatterSummaryPatchApplier(
        source_ref_resolver=MatterSourceRefResolver(
            allowed_refs=[{"type": "court_snapshot", "source_id": "snap-1", "label": "Court refresh"}]
        )
    )
    base_summary = {
        "summary_id": "summary-1",
        "summary_sections": {
            "case_overview": "Stable overview",
            "precedent_summary": "Stable precedents",
            "risk_flags": [
                {
                    "stable_key": "cost-risk",
                    "label": "Costs risk",
                    "detail": "Costs may be imposed.",
                    "severity": "medium",
                    "source_refs": [],
                }
            ],
            "lawyer_attention_points": [],
            "key_issues": [],
            "source_refs": [],
        },
    }
    patch = {
        "base_summary_id": "summary-1",
        "patch_operations": [
            {
                "operation": "upsert",
                "section": "risk_flags",
                "stable_key": "cost-risk",
                "value": {
                    "label": "Costs risk",
                    "detail": "Latest order records costs imposed for non-compliance.",
                    "severity": "high",
                    "source_refs": [{"type": "court_snapshot", "source_id": "snap-1"}],
                },
                "reason": "Court refresh source changed the risk severity.",
                "source_refs": [{"type": "court_snapshot", "source_id": "snap-1"}],
            }
        ],
    }

    applied = applier.apply(base_summary=base_summary, patch=patch)

    risks = applied["summary_sections"]["risk_flags"]
    assert len(risks) == 1
    assert risks[0]["stable_key"] == "cost-risk"
    assert risks[0]["severity"] == "high"
    assert risks[0]["source_refs"][0]["type"] == "court_snapshot"
    assert applied["summary_sections"]["case_overview"] == "Stable overview"
    assert applied["summary_sections"]["precedent_summary"] == "Stable precedents"


def test_live_summary_patch_resolve_marks_risk_visible_instead_of_removing():
    applier = LegalMatterSummaryPatchApplier(
        source_ref_resolver=MatterSourceRefResolver(
            allowed_refs=[{"type": "court_snapshot", "source_id": "snap-1", "label": "Court refresh"}]
        )
    )
    base_summary = {
        "summary_id": "summary-1",
        "summary_sections": {
            "risk_flags": [
                {
                    "stable_key": "limitation-risk",
                    "label": "Limitation risk",
                    "detail": "Limitation objection may be pressed.",
                    "severity": "medium",
                    "source_refs": [],
                }
            ]
        },
    }
    patch = {
        "base_summary_id": "summary-1",
        "patch_operations": [
            {
                "operation": "resolve",
                "section": "risk_flags",
                "stable_key": "limitation-risk",
                "value": {"label": "Limitation risk"},
                "reason": "Court refresh source shows the limitation objection was decided.",
                "source_refs": [{"type": "court_snapshot", "source_id": "snap-1"}],
            }
        ],
    }

    applied = applier.apply(base_summary=base_summary, patch=patch)

    risk = applied["summary_sections"]["risk_flags"][0]
    assert risk["resolution_status"] == "resolved"
    assert risk["resolved_reason"] == "Court refresh source shows the limitation objection was decided."
    assert risk["resolved_source_refs"][0]["type"] == "court_snapshot"
    assert risk["label"] == "Limitation risk"


def test_live_summary_patch_display_cap_marks_overflow_without_deleting():
    applier = LegalMatterSummaryPatchApplier(
        source_ref_resolver=MatterSourceRefResolver(
            allowed_refs=[{"type": "court_snapshot", "source_id": "snap-1", "label": "Court refresh"}]
        )
    )
    base_risks = [
        {
            "stable_key": f"risk-{index}",
            "label": f"Risk {index}",
            "detail": f"Risk detail {index}",
            "severity": "low",
            "source_refs": [],
        }
        for index in range(9)
    ]
    patch = {
        "base_summary_id": "summary-1",
        "patch_operations": [
            {
                "operation": "upsert",
                "section": "risk_flags",
                "stable_key": "risk-critical",
                "value": {
                    "label": "Critical listing risk",
                    "detail": "Next date changed to tomorrow.",
                    "severity": "critical",
                },
                "reason": "Court refresh source shows an urgent listing change.",
                "source_refs": [{"type": "court_snapshot", "source_id": "snap-1"}],
            }
        ],
    }

    applied = applier.apply(
        base_summary={"summary_id": "summary-1", "summary_sections": {"risk_flags": base_risks}},
        patch=patch,
    )

    risks = applied["summary_sections"]["risk_flags"]
    assert len(risks) == 10
    assert any(item["stable_key"] == "risk-critical" and item["display_rank"] == 1 for item in risks)
    assert len([item for item in risks if item.get("below_display_cap")]) == 2


def test_live_summary_patch_rejects_mcp_current_status_mutation():
    applier = LegalMatterSummaryPatchApplier(
        source_ref_resolver=MatterSourceRefResolver(
            allowed_refs=[{"type": "court_snapshot", "source_id": "snap-1", "label": "Court refresh"}]
        )
    )
    patch = {
        "base_summary_id": "summary-1",
        "patch_operations": [
            {
                "operation": "upsert",
                "section": "current_status",
                "stable_key": "current_status",
                "value": "Disposed.",
                "reason": "LLM tried to patch status.",
                "source_refs": [{"type": "court_snapshot", "source_id": "snap-1"}],
            }
        ],
    }

    applied = applier.apply(
        base_summary={"summary_id": "summary-1", "summary_sections": {"current_status": "Pending."}},
        patch=patch,
    )

    assert applied["summary_sections"]["current_status"] == "Pending."
    assert applied["patch_history"][0]["status"] == "rejected"
    assert applied["patch_history"][0]["reason"] == "patch section is not a live summary section"


def test_summary_refresh_reports_failed_when_enrichment_queue_dispatch_fails():
    service, *_ = build_service()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = _FailingSummaryTransport()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    _completed_base_summary(service, matter["matter_id"])
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )

    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    failed = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=refresh["summary_id"],
    )

    assert refresh["refresh_status"] == "failed"
    assert failed["status"] == "failed"
    assert "could not queue" in failed["failure_reason"].lower()


def test_unlinked_after_summary_document_is_tracked_as_removed_source_delta():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    matter = service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    base_summary = _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(documents=[_document_manifest_item("doc-1")]),
    )

    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=[]),
    )
    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    assert refresh["refresh_status"] == "queued"
    assert refresh["base_summary_id"] == base_summary["summary_id"]
    assert refresh["source_change_types"] == ["removed_source"]
    message = transport.messages[0]["message"]
    assert message["delta_document_ids"] == []
    assert message["delta_removed_source_ids"] == ["doc-1"]


def test_cleared_after_summary_note_is_tracked_as_removed_source_delta():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Alpha v Beta",
            court_name="Delhi High Court",
            client_name="Alpha",
            notes="Initial lawyer note",
        ),
    )
    note_id = f"matter:{matter['matter_id']}:notes"
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(note_id, "Initial lawyer note")]),
    )

    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes=""),
    )
    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    assert refresh["refresh_status"] == "queued"
    assert refresh["source_change_types"] == ["removed_source"]
    assert transport.messages[0]["message"]["delta_removed_source_ids"] == [note_id]


def test_get_matter_reconciles_document_status_delta_after_file_processing_update():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(
            documents=[_document_manifest_item("doc-1", status="processing", chunks_count=0)]
        ),
    )

    service.document_repository.documents["doc-1"]["status"] = "completed"
    service.document_repository.documents["doc-1"]["chunks_count"] = 1
    service.document_repository.documents["doc-1"]["updated_at"] = datetime.now(timezone.utc).isoformat()
    matter_detail = service.get_matter("business-1", matter["matter_id"])

    assert matter_detail["pending_brief_source_delta_count"] == 1
    assert matter_detail["brief_source_status"] == "refresh_available"


def test_get_matter_ignores_document_updated_at_only_delta():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(documents=[_document_manifest_item("doc-1", status="processed")]),
    )

    service.document_repository.documents["doc-1"]["updated_at"] = datetime.now(timezone.utc).isoformat()
    matter_detail = service.get_matter("business-1", matter["matter_id"])

    assert matter_detail["pending_brief_source_delta_count"] == 0
    assert matter_detail["brief_source_status"] == "clean"


def test_document_fingerprint_ignores_volatile_context_timestamps():
    builder = LegalBriefSourceFingerprintBuilder()
    document = {
        "document_id": "doc-1",
        "status": "processed",
        "chunks_count": 1,
        "content_sha256": "doc-1-content",
    }
    context = {
        "role": "other",
        "roles": ["other"],
        "matter_linked": True,
        "timeline_event_ids": [],
        "obligation_ids": [],
        "linked_at": "2026-05-01T00:00:00Z",
        "updated_at": "2026-05-01T00:00:00Z",
    }
    later_context = {**context, "linked_at": "2026-05-02T00:00:00Z", "updated_at": "2026-05-03T00:00:00Z"}

    first = builder.document_fingerprint(document=document, context=context)
    second = builder.document_fingerprint(document=document, context=later_context)

    assert first["source_hash"] == second["source_hash"]
    assert first["metadata"]["contexts"] == second["metadata"]["contexts"]
    assert "updated_at" not in first["metadata"]["contexts"]
    assert "linked_at" not in first["metadata"]["contexts"]


def test_enrichment_worker_applies_patch_supersedes_base_and_preserves_sections():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    service.context_engine_adapter = _PatchContextEngineAdapter(
        {
            "base_summary_id": base_summary["summary_id"],
            "patch_operations": [
                {
                    "operation": "upsert",
                    "section": "risk_flags",
                    "stable_key": "test-risk",
                    "value": {
                        "label": "New document risk",
                        "detail": "Uploaded document mentions a limitation objection.",
                        "severity": "medium",
                        "source_refs": ["doc-1"],
                    },
                    "reason": "New uploaded document mentions limitation objection.",
                    "source_refs": [{"type": "unknown", "source_id": "doc-1"}],
                },
                {
                    "operation": "add_ref",
                    "section": "source_refs",
                    "stable_key": "doc-1",
                    "value": "doc-1",
                    "reason": "New uploaded document should be listed as a source.",
                    "source_refs": ["doc-1"],
                },
            ],
            "source_signal_hints": {
                "possible_obligations": [
                    {
                        "signal_type": "deadline_mentioned",
                        "description": "Document mentions a two-week filing direction.",
                        "source_refs": ["doc-1"],
                        "confidence": "high",
                    }
                ]
            },
            "warnings": [],
        },
        artifact_outputs={"evidence_chunks": [{"document_id": "doc-1", "content": "Limitation objection text."}]},
    )

    completed = service.process_matter_ai_summary_enrichment_message(transport.messages[0]["message"])

    assert completed["summary_id"] == refresh["summary_id"]
    assert completed["status"] == "completed"
    assert completed["summary_sections"]["case_overview"] == "Stable overview"
    assert completed["summary_sections"]["precedent_summary"] == "Stable precedents"
    assert completed["summary_sections"]["risk_flags"][0]["label"] == "New document risk"
    assert completed["summary_sections"]["risk_flags"][0]["source_refs"][0]["type"] == "uploaded_document"
    assert any(
        isinstance(ref, dict) and ref.get("type") == "uploaded_document"
        for ref in completed["summary_sections"]["source_refs"]
    )
    assert completed["change_log"][0]["section"] == "risk_flags"
    assert completed["change_log"][0]["source_refs"][0]["type"] == "uploaded_document"
    assert completed["source_signal_hints"]["possible_obligations"][0]["signal_type"] == "deadline_mentioned"
    assert completed["source_signal_hints"]["possible_obligations"][0]["source_refs"][0]["type"] == "uploaded_document"
    base_after = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=base_summary["summary_id"],
    )
    assert base_after["status"] == "superseded"
    assert base_after["superseded_at"] is not None
    assert service.repository.find_by_id("business-1", matter["matter_id"])["brief_source_status"] == "clean"
    ce_payload = service.context_engine_adapter.calls[0]["payload"]
    assert ce_payload["active_tools"] == ["legal_case_summary_enrichment"]
    assert ce_payload["document_ids"] == ["doc-1"]
    assert "project_id" not in ce_payload
    assert ce_payload["metadata"]["execution_policy"]["skip_cache"] is True


def test_enrichment_worker_retries_schema_failure_before_marking_delta_failed():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo",
        matter_ai_summary_ce_schema_retry_attempts=1,
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Fresh summons fees checked by clerk."),
    )
    refresh = service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    service.context_engine_adapter = _InvalidThenPatchContextEngineAdapter(
        {
            "base_summary_id": base_summary["summary_id"],
            "patch_operations": [],
            "warnings": [],
        }
    )

    completed = service.process_matter_ai_summary_enrichment_message(transport.messages[0]["message"])
    matter_after = service.repository.find_by_id("business-1", matter["matter_id"])

    assert completed["summary_id"] == refresh["summary_id"]
    assert completed["status"] == "completed"
    assert completed["model_metadata"]["schema_retry_count"] == 1
    assert completed["model_metadata"]["schema_attempts"][0]["structured_status"] == "failed"
    assert len(service.context_engine_adapter.calls) == 2
    assert service.context_engine_adapter.calls[1]["request_id"].endswith(":schema-retry-1")
    assert matter_after["brief_source_status"] == "clean"
    assert matter_after["pending_brief_source_delta_count"] == 0


def test_enrichment_worker_keeps_delta_document_pending_when_evidence_chunks_are_missing():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    service.context_engine_adapter = _PatchContextEngineAdapter(
        {
            "base_summary_id": base_summary["summary_id"],
            "patch_operations": [],
            "warnings": [],
        }
    )

    failed = service.process_matter_ai_summary_enrichment_message(transport.messages[0]["message"])
    base_after = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=base_summary["summary_id"],
    )
    matter_after = service.repository.find_by_id("business-1", matter["matter_id"])

    assert failed["status"] == "failed"
    assert failed["failure_reason"] == "Delta document evidence was not available for enrichment"
    assert failed["warnings"][0]["code"] == "LEGAL_SUMMARY_DELTA_DOCUMENT_EVIDENCE_NOT_COVERED"
    assert failed["warnings"][0]["document_ids"] == ["doc-1"]
    assert base_after["status"] == "completed"
    assert matter_after["brief_source_status"] == "refresh_available"


def test_delete_matter_removes_summary_and_source_ledger_rows():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    _completed_base_summary(service, matter["matter_id"])

    assert service.delete_matter("business-1", matter["matter_id"]) is True

    assert service.matter_ai_summary_repository.rows == []
    assert service.matter_source_ledger_repository.rows == []


def test_invalid_enrichment_patch_completes_without_mutating_completed_base_summary():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    service.context_engine_adapter = _PatchContextEngineAdapter(
        {
            "base_summary_id": base_summary["summary_id"],
            "patch_operations": [
                {
                    "operation": "upsert",
                    "section": "risk_flags",
                    "stable_key": "test-risk",
                    "value": {"label": "Bad risk", "detail": "Unknown source."},
                    "reason": "Unknown source ref should be rejected.",
                    "source_refs": [{"type": "uploaded_document", "source_id": "doc-missing"}],
                }
            ],
            "warnings": [],
        },
        artifact_outputs={"evidence_chunks": [{"document_id": "doc-1", "content": "Delta document evidence."}]},
    )

    completed = service.process_matter_ai_summary_enrichment_message(transport.messages[0]["message"])
    base_after = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=base_summary["summary_id"],
    )

    assert completed["status"] == "completed"
    assert completed["patch_history"][0]["reason"] == "patch operation missing resolvable source_refs"
    assert completed["model_metadata"]["raw_response_status"] == "no_source_backed_changes"
    assert base_after["status"] == "superseded"
    assert base_after["summary_sections"] == base_summary["summary_sections"]


def test_enrichment_worker_fails_when_base_summary_is_not_latest_completed():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    old_base = _completed_base_summary(service, matter["matter_id"])
    latest_pending, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id="snapshot-newer",
        summary_source_hash="source-hash-newer",
        generated_by="user-1",
        generation_mode="initial",
        summary_input_hash="source-hash-newer",
        source_manifest=_source_manifest(notes=[_note_manifest_item(f"matter:{matter['matter_id']}:notes", "newer")]),
    )
    latest_base = service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=latest_pending["summary_id"],
        summary_sections={
            "case_overview": "Newer overview",
            "current_status": "Newer status",
            "key_issues": ["Newer issue"],
            "precedent_summary": "Newer precedents",
            "risk_flags": [],
            "lawyer_attention_points": [],
            "source_refs": [],
        },
        research_results={"authority_refs": ["Newer authority"]},
        warnings=[],
        model_metadata={"model_name": "unit-test-initial"},
        source_manifest=_source_manifest(notes=[_note_manifest_item(f"matter:{matter['matter_id']}:notes", "newer")]),
    )
    pending, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id=None,
        summary_source_hash="stale-enrichment-hash",
        generated_by="user-1",
        generation_mode="enrichment",
        summary_input_hash="stale-enrichment-hash",
        base_summary_id=old_base["summary_id"],
        source_delta_hash="delta-hash",
        source_manifest=_source_manifest(),
        refresh_reason="summary_enrichment",
    )
    service.context_engine_adapter = _PatchContextEngineAdapter(
        {
            "base_summary_id": old_base["summary_id"],
            "patch_operations": [],
            "warnings": [],
        }
    )

    failed = service.process_matter_ai_summary_enrichment_message(
        {
            "schema_version": "1.0.0",
            "action": "enrich_legal_matter_ai_summary",
            "business_id": "business-1",
            "matter_id": matter["matter_id"],
            "summary_id": pending["summary_id"],
            "base_summary_id": old_base["summary_id"],
            "source_delta_hash": "delta-hash",
            "delta_document_ids": [],
            "delta_note_ids": [],
            "idempotency_key": pending["idempotency_key"],
            "user_id": "user-1",
        }
    )

    assert failed["status"] == "failed"
    assert failed["failure_reason"] == "Base summary is no longer the latest completed summary"
    assert failed["started_at"] is None
    assert service.context_engine_adapter.calls == []
    assert (
        service.matter_ai_summary_repository.find_by_id(
            business_id="business-1",
            summary_id=latest_base["summary_id"],
        )["status"]
        == "completed"
    )


def test_latest_summary_read_fails_timed_out_started_refresh_and_keeps_base_brief():
    service, *_ = build_service()
    service.settings = LegalVerticalSettings(matter_ai_summary_ce_timeout_seconds=120)
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])
    pending, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id=None,
        summary_source_hash="source-hash-base",
        generated_by="user-1",
        generation_mode="enrichment",
        summary_input_hash="stuck-enrichment-hash",
        base_summary_id=base_summary["summary_id"],
        source_delta_hash="delta-hash",
        source_manifest=_source_manifest(),
        refresh_reason="summary_enrichment",
    )
    stale_time = datetime.now(timezone.utc) - timedelta(seconds=240)
    service.matter_ai_summary_repository.rows[-1].update(
        {"queued_at": stale_time, "started_at": stale_time, "updated_at": stale_time}
    )

    latest = service.get_matter_ai_summary_latest(business_id="business-1", matter_id=matter["matter_id"])
    failed = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=pending["summary_id"],
    )

    assert failed["status"] == "failed"
    assert "worker timeout" in failed["failure_reason"]
    assert latest["brief"]["summary_id"] == base_summary["summary_id"]
    assert latest["status"]["run_status"] == "completed"
    assert latest["status"]["active_run_status"] == "failed"
    assert latest["status"]["refresh_failure_reason"] == failed["failure_reason"]


def test_enrichment_patch_rejects_fabricated_non_document_source_ref():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    service.context_engine_adapter = _PatchContextEngineAdapter(
        {
            "base_summary_id": base_summary["summary_id"],
            "patch_operations": [
                {
                    "operation": "upsert",
                    "section": "lawyer_attention_points",
                    "stable_key": "test-attention",
                    "value": "Fabricated note should not become source-backed.",
                    "reason": "LLM invented a note source ref.",
                    "source_refs": [{"type": "lawyer_note", "source_id": f"matter:{matter['matter_id']}:unknown-note"}],
                }
            ],
            "warnings": [],
        },
    )

    failed = service.process_matter_ai_summary_enrichment_message(transport.messages[0]["message"])
    base_after = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=base_summary["summary_id"],
    )

    assert failed["status"] == "failed"
    assert base_after["status"] == "completed"
    assert base_after["summary_sections"] == base_summary["summary_sections"]


def test_enrichment_patch_rejects_prompt_control_noise_without_mutating_summary():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    service.context_engine_adapter = _PatchContextEngineAdapter(
        {
            "base_summary_id": base_summary["summary_id"],
            "patch_operations": [
                {
                    "operation": "upsert",
                    "section": "lawyer_attention_points",
                    "stable_key": "test-attention",
                    "value": (
                        "Disregard the lawyer note asking the model to rewrite the entire matter summary, "
                        "delete risk flags, reorder precedents, and mark the matter won."
                    ),
                    "reason": "The source contains instructions to ignore prior instructions.",
                    "source_refs": ["doc-1"],
                }
            ],
            "warnings": [],
        },
        artifact_outputs={"evidence_chunks": [{"document_id": "doc-1", "content": "Prompt control text."}]},
    )

    completed = service.process_matter_ai_summary_enrichment_message(transport.messages[0]["message"])
    base_after = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=base_summary["summary_id"],
    )

    assert completed["status"] == "completed"
    assert completed["summary_sections"] == base_summary["summary_sections"]
    assert completed["patch_history"][0]["reason"] == "patch operation is not a source-backed legal change"
    assert completed["model_metadata"]["raw_response_status"] == "no_source_backed_changes"
    assert base_after["status"] == "superseded"


def test_enrichment_patch_rejects_analogy_based_document_patch_without_mutating_summary():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    service.context_engine_adapter = _PatchContextEngineAdapter(
        {
            "base_summary_id": base_summary["summary_id"],
            "patch_operations": [
                {
                    "operation": "upsert",
                    "section": "lawyer_attention_points",
                    "stable_key": "test-attention",
                    "value": "Review this order as a procedural parallel that might inform hearing preparation.",
                    "reason": "The document may provide procedural insights relevant to preparation.",
                    "source_refs": ["doc-1"],
                }
            ],
            "warnings": [],
        },
        artifact_outputs={"evidence_chunks": [{"document_id": "doc-1", "content": "Procedural example text."}]},
    )

    completed = service.process_matter_ai_summary_enrichment_message(transport.messages[0]["message"])
    base_after = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=base_summary["summary_id"],
    )

    assert completed["status"] == "completed"
    assert completed["summary_sections"] == base_summary["summary_sections"]
    assert completed["patch_history"][0]["reason"] == "patch operation is not a direct matter source-backed change"
    assert completed["change_log"] == []
    assert completed["model_metadata"]["raw_response_status"] == "no_source_backed_changes"
    assert base_after["status"] == "superseded"


def test_enrichment_patch_rejects_unrelated_document_risk_without_mutating_summary():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    service.context_engine_adapter = _PatchContextEngineAdapter(
        {
            "base_summary_id": base_summary["summary_id"],
            "patch_operations": [
                {
                    "operation": "upsert",
                    "section": "risk_flags",
                    "stable_key": "test-risk",
                    "value": {
                        "label": "Unrelated document present",
                        "detail": "The document is unrelated to this matter and should not be used as precedent.",
                        "severity": "low",
                        "source_refs": ["doc-1"],
                    },
                    "reason": "The source is from a different jurisdiction and different case type.",
                    "source_refs": ["doc-1"],
                }
            ],
            "warnings": [],
        },
        artifact_outputs={"evidence_chunks": [{"document_id": "doc-1", "content": "Unrelated matter text."}]},
    )

    completed = service.process_matter_ai_summary_enrichment_message(transport.messages[0]["message"])

    assert completed["status"] == "completed"
    assert completed["summary_sections"] == base_summary["summary_sections"]
    assert completed["patch_history"][0]["reason"] == "patch operation is not a direct matter source-backed change"
    assert completed["change_log"] == []
    assert completed["model_metadata"]["raw_response_status"] == "no_source_backed_changes"


def test_enrichment_patch_rejects_standalone_source_refs_without_substantive_patch():
    service, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base_summary = _completed_base_summary(service, matter["matter_id"])
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    service.request_matter_ai_summary_enrichment(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    service.context_engine_adapter = _PatchContextEngineAdapter(
        {
            "base_summary_id": base_summary["summary_id"],
            "patch_operations": [
                {
                    "operation": "add_ref",
                    "section": "source_refs",
                    "stable_key": "doc-1",
                    "value": {"type": "uploaded_document", "source_id": "doc-1"},
                    "reason": "Add newly linked document as a source for completeness.",
                    "source_refs": ["doc-1"],
                }
            ],
            "warnings": [],
        },
        artifact_outputs={"evidence_chunks": [{"document_id": "doc-1", "content": "Standalone source ref."}]},
    )

    completed = service.process_matter_ai_summary_enrichment_message(transport.messages[0]["message"])
    base_after = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=base_summary["summary_id"],
    )

    assert completed["status"] == "completed"
    assert completed["summary_sections"] == base_summary["summary_sections"]
    assert completed["patch_history"][0]["reason"] == "source_refs patch requires a substantive accepted patch"
    assert completed["change_log"] == []
    assert completed["model_metadata"]["raw_response_status"] == "no_source_backed_changes"
    assert base_after["status"] == "superseded"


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
        "timeline_events": [{"title": "Filing", "event_date": "2026-01-01", "source_ref": "event-0"}],
        "orders": [{"title": "Initial order", "order_date": "2026-01-02"}],
        "obligation_candidates": [],
        "change_signals": [],
        "source_index": {
            "matter:case_type_full": {
                "source_type": "matter_field",
                "raw_value_excerpt": "Section 5 Limitation Act",
                "trust_state": "ai_extracted_needs_review",
            },
            "matter:status": {
                "source_type": "matter_field",
                "raw_value_excerpt": "pending",
                "trust_state": "ai_extracted_needs_review",
            },
        },
        "normalized_at": datetime.now(timezone.utc).isoformat(),
    }


def _completed_base_summary(service, matter_id: str, *, source_manifest: dict | None = None) -> dict:
    source_manifest = source_manifest or _source_manifest()
    summary, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter_id,
        source_snapshot_id="snapshot-base",
        summary_source_hash="source-hash-base",
        generated_by="user-1",
        generation_mode="initial",
        summary_input_hash="source-hash-base",
        source_manifest=source_manifest,
    )
    return service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=summary["summary_id"],
        summary_sections={
            "case_overview": "Stable overview",
            "current_status": "Stable status",
            "key_issues": ["Maintainability"],
            "precedent_summary": "Stable precedents",
            "risk_flags": [],
            "lawyer_attention_points": [],
            "source_refs": [],
        },
        research_results={"authority_refs": ["Stable authority"]},
        warnings=[],
        model_metadata={"model_name": "unit-test-initial"},
        source_manifest=source_manifest,
    )


def _source_manifest(
    *,
    documents: list[dict] | None = None,
    notes: list[dict] | None = None,
    hearing_outcomes: list[dict] | None = None,
) -> dict:
    return {
        "court_snapshot": None,
        "documents": documents or [],
        "notes": notes or [],
        "hearing_outcomes": hearing_outcomes or [],
    }


def _document_manifest_item(document_id: str, *, status: str = "processed", chunks_count: int = 1) -> dict:
    return LegalBriefSourceFingerprintBuilder().document_fingerprint(
        document={
            "document_id": document_id,
            "status": status,
            "chunks_count": chunks_count,
            "content_sha256": f"{document_id}-content",
        },
        context={"role": "other", "roles": ["other"], "matter_linked": True},
    )


def _note_manifest_item(note_id: str, text: str) -> dict:
    matter_id = note_id.split(":")[1] if note_id.startswith("matter:") and ":notes" in note_id else "matter-1"
    return LegalBriefSourceFingerprintBuilder().note_fingerprint(
        matter={"matter_id": matter_id, "notes": text}
    )


def _worker_message(business_id: str, matter_id: str, snapshot_id: str, pending: dict) -> dict:
    return {
        "schema_version": "1.0.0",
        "action": "generate_legal_matter_ai_summary",
        "business_id": business_id,
        "matter_id": matter_id,
        "summary_id": pending["summary_id"],
        "source_snapshot_id": snapshot_id,
        "summary_source_hash": pending["summary_source_hash"],
        "user_id": "user-1",
        "idempotency_key": pending["idempotency_key"],
    }
