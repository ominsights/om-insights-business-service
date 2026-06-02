from __future__ import annotations

from datetime import datetime, timezone

from models.verticals.legal import CreateLegalMatterRequest, LogLegalHearingOutcomeRequest, UpdateLegalMatterRequest
from services.context_engine.errors import ContextEngineTimeoutError
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.matters.source_context.fingerprint import (
    SYSTEM_GENERATED_IMPORT_NOTE,
    LegalBriefSourceFingerprintBuilder,
)
from services.verticals.legal.matters.summary.schema_recovery.diagnostics import (
    LegalMatterSummarySchemaDiagnostic,
    LegalMatterSummarySchemaError,
    diagnostic_from_exception,
    payload_from_diagnostic,
)
from services.verticals.legal.matters.summary.schema_recovery.workflow import (
    LegalMatterAISummarySchemaRecoveryMixin,
)
from tests.verticals.legal.test_import_service import (
    FakeMatterAISummaryTransport,
    build_service,
)


class _SummaryContextEngineAdapter:
    def __init__(self, response: dict | list[dict] | None = None) -> None:
        if isinstance(response, list):
            self.responses = list(response)
        else:
            self.responses = [response or _ce_summary_response()]
        self.calls: list[dict] = []

    def extract_structured(self, payload: dict, *, request_id: str | None = None):
        self.calls.append({"payload": payload, "request_id": request_id})
        response = self.responses[min(len(self.calls) - 1, len(self.responses) - 1)]
        if isinstance(response, str):
            return {
                "response": response,
                "model_name": "unit-test-summary-model",
                "token_usage": {"total": 100},
                "tools_used": [payload.get("active_tools", ["unknown"])[0]],
            }
        return {
            "structured_data": response,
            "model_name": response.get("model_name", "unit-test-summary-model"),
            "token_usage": {"total": response.get("tokens_used", 100)},
            "tools_used": ["legal_case_intelligence_brief"],
        }


class _CallbackContextEngineAdapter(_SummaryContextEngineAdapter):
    def __init__(self, response: dict | list[dict] | None = None, *, after_call=None) -> None:
        super().__init__(response)
        self.after_call = after_call

    def extract_structured(self, payload: dict, *, request_id: str | None = None):
        result = super().extract_structured(payload, request_id=request_id)
        if self.after_call:
            self.after_call(payload=payload, request_id=request_id, call_count=len(self.calls))
        return result


class _TimeoutContextEngineAdapter:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def extract_structured(self, payload: dict, *, request_id: str | None = None):
        self.calls.append({"payload": payload, "request_id": request_id})
        raise ContextEngineTimeoutError("Structured extraction timed out")


def test_summary_schema_recovery_bounds_child_ce_request_ids_to_ce_contract():
    raw_request_id = f"legal-matter-intelligence-brief-business-{'x' * 120}:schema-repair-1"

    bounded = LegalMatterAISummarySchemaRecoveryMixin._bounded_ce_request_id(raw_request_id)

    assert len(bounded) <= 100
    assert bounded != raw_request_id
    assert bounded.rsplit(":", 1)[-1]


def test_import_boilerplate_note_is_not_lawyer_note_source():
    builder = LegalBriefSourceFingerprintBuilder()

    assert builder.note_fingerprint(
        matter={
            "matter_id": "matter-1",
            "notes": "Imported from court data. Review imported fields.",
        }
    ) is None
    assert builder.note_fingerprint(
        matter={
            "matter_id": "matter-1",
            "notes": "Imported from court data. Review all imported fields before " "relying on them.",
        }
    ) is None

    note = builder.note_fingerprint(matter={"matter_id": "matter-1", "notes": "Review IA papers before next date."})

    assert note is not None
    assert note["source_type"] == "lawyer_note"
    assert note["title"] == "Matter notes"


def test_initial_brief_change_summary_ignores_model_supplied_refresh_sections():
    service, *_ = build_service()

    summary = service._brief_change_summary(
        parsed={
            "brief_change_summary": {
                "update_scope": "material",
                "headline": "Initial legal matter intelligence brief generated.",
                "changed_sections": ["case_overview", "current_status"],
                "change_log": [{"section": "case_overview", "operation": "updated"}],
            }
        },
        base_summary=None,
        summary_sections={"case_overview": "Alpha v Beta", "current_status": "Pending"},
    )

    assert summary["update_scope"] == "initial"
    assert summary["changed_sections"] == []
    assert summary["change_log"] == []
    assert summary["headline"] == "Initial legal matter intelligence brief generated."


def test_schema_recovery_uses_raw_failed_tool_output_when_ce_returns_failure_wrapper():
    malformed = '{"status":"completed","matter_ai_summary":{"unexpected_model_field":"Alpha v Beta is pending."}}'
    diagnostic = LegalMatterSummarySchemaDiagnostic(
        schema_error_code="tool_status_failed",
        error_message="Tool failed schema validation",
        has_structured_data=True,
        structured_keys=["raw_failed_response", "status"],
        has_response_text=True,
        response_prefix=malformed[:160],
        model_name="unit-test",
        tools_used=["legal_case_intelligence_brief"],
        degradation_level="full",
        degraded_reason="Template output validation failed",
        raw_structured_data={"status": "failed", "raw_failed_response": malformed},
        raw_response_text=None,
    )

    payload = payload_from_diagnostic(diagnostic)

    assert payload == {
        "status": "completed",
        "matter_ai_summary": {"unexpected_model_field": "Alpha v Beta is pending."},
    }


def test_schema_recovery_extracts_raw_output_from_nested_ce_failure_details():
    malformed = '{"status":"completed","matter_ai_summary":{"summary_sections":{"case_overview":"Alpha pending."}}}'
    exc = LegalMatterSummarySchemaError(
        "tool_status_failed",
        "CE matter summary tool returned failed status",
        raw_payload={
            "status": "failed",
            "error": {
                "details": {
                    "raw_output": malformed,
                }
            },
        },
    )

    diagnostic = diagnostic_from_exception(exc, {"structured_data": exc.raw_payload})

    assert payload_from_diagnostic(diagnostic) == {
        "status": "completed",
        "matter_ai_summary": {"summary_sections": {"case_overview": "Alpha pending."}},
    }


def test_summary_parser_accepts_partial_useful_core_sections_and_defaults_optional_metadata():
    service, *_ = build_service()

    parsed = service._matter_ai_summary_from_ce_response(
        {
            "structured_data": {
                "status": "partial",
                "matter_ai_summary": {
                    "summary_sections": {
                        "case_overview": "Alpha v Beta remains pending based on checked court facts."
                    }
                },
            },
            "model_name": "unit-test-summary-model",
            "token_usage": {"total": 120},
        }
    )

    assert parsed["summary_sections"] == {
        "case_overview": "Alpha v Beta remains pending based on checked court facts."
    }
    assert parsed["research_results"] == {}
    assert parsed["research_manifest"] == {}
    assert parsed["brief_change_summary"] == {}
    assert parsed["warnings"] == []
    assert parsed["model_metadata"]["tool_slug"] == "legal_case_intelligence_brief"


def test_summary_parser_rejects_placeholder_only_sections():
    service, *_ = build_service()

    try:
        service._matter_ai_summary_from_ce_response(
            {
                "structured_data": {
                    "matter_ai_summary": {
                        "summary_sections": {
                            "case_overview": "Could not determine from returned content.",
                            "key_issues": [],
                            "lawyer_attention_points": [],
                        }
                    }
                }
            }
        )
    except LegalMatterSummarySchemaError as exc:
        assert exc.code == "unrelated_or_unusable_content"
    else:
        raise AssertionError("Expected placeholder-only summary sections to be rejected")


def test_summary_parser_accepts_legal_use_of_failed_or_error_words():
    service, *_ = build_service()

    parsed = service._matter_ai_summary_from_ce_response(
        {
            "structured_data": {
                "matter_ai_summary": {
                    "summary_sections": {
                        "current_status": "The respondent failed to file objections as reflected in the checked order."
                    }
                }
            }
        }
    )

    assert parsed["summary_sections"]["current_status"].startswith("The respondent failed to file")


def test_summary_parser_accepts_useful_status_with_not_available_phrase():
    service, *_ = build_service()

    parsed = service._matter_ai_summary_from_ce_response(
        {
            "structured_data": {
                "matter_ai_summary": {
                    "summary_sections": {
                        "current_status": (
                            "The matter remains pending; next date is not available in the checked source."
                        )
                    }
                }
            }
        }
    )

    assert "not available" in parsed["summary_sections"]["current_status"]


def test_summary_parser_accepts_one_line_takeaway_as_useful_core_content():
    service, *_ = build_service()

    parsed = service._matter_ai_summary_from_ce_response(
        {
            "structured_data": {
                "matter_ai_summary": {
                    "summary_sections": {
                        "one_line_takeaway": "The matter is pending and needs latest order verification."
                    }
                }
            }
        }
    )

    assert parsed["summary_sections"]["one_line_takeaway"].startswith("The matter is pending")


def test_initial_summary_generation_is_idempotent_and_uses_one_intelligence_tool_queue_path():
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
    assert first["generation_mode"] == "initial"
    assert first["research_policy"] == "bounded_research"
    assert len(service.matter_ai_summary_repository.rows) == 1
    assert len(transport.messages) == 1
    assert transport.messages[0]["message"]["action"] == "generate_legal_matter_ai_summary"
    assert transport.messages[0]["deduplication_id"] == first["idempotency_key"]


def test_initial_summary_generation_can_use_local_worker_without_sqs(monkeypatch):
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


def test_user_triggered_refresh_queues_delta_aware_complete_brief_without_research_by_default():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original hearing note.")
    base = _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original hearing note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="New hearing note with changed directions."),
    )

    refresh = service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    queued = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=refresh["summary_id"],
    )
    assert refresh["refresh_status"] == "queued"
    assert refresh["refresh_mode"] == "delta_aware_refresh"
    assert refresh["source_change_types"] == ["lawyer_note"]
    assert refresh["research_policy"] == "reuse_existing"
    assert queued["generation_mode"] == "delta_aware_refresh"
    assert queued["research_policy"] == "reuse_existing"
    assert queued["base_summary_id"] == base["summary_id"]
    assert queued["refresh_reason"] == "manual_refresh"
    assert len(transport.messages) == 1


def test_representation_context_change_is_refresh_relevant_source_delta():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = _matter_with_snapshot(service, snapshot_repository)
    old_context = _representation_context(
        represented_side="respondent",
        selected=[("respondent:0", 1, "Beta One")],
    )
    service.repository.update(
        "business-1",
        matter["matter_id"],
        {
            "client_name": "Beta One",
            "client_role": "respondent",
            "opponent_name": "Alpha",
            "petitioners": ["Alpha"],
            "respondents": ["Beta One", "Beta Two"],
            "representation_context": old_context,
        },
    )
    matter = service.repository.find_by_id("business-1", matter["matter_id"])
    old_representation_source = LegalBriefSourceFingerprintBuilder().representation_fingerprint(matter=matter)
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(representation_context=[old_representation_source]),
    )

    new_context = _representation_context(
        represented_side="respondent",
        selected=[("respondent:1", 2, "Beta Two")],
    )
    service.repository.update(
        "business-1",
        matter["matter_id"],
        {
            "client_name": "Beta Two",
            "representation_context": new_context,
        },
    )

    refresh = service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    queued = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=refresh["summary_id"],
    )

    assert refresh["brief_source_status"] == "refresh_available"
    assert refresh["reviewable_source_delta_count"] == 1
    assert refresh["source_delta_count"] == 1
    assert refresh["source_change_types"] == ["representation_context"]
    assert queued["source_manifest"]["representation_context"][0]["source_type"] == "representation_context"
    assert (
        queued["source_manifest"]["representation_context"][0]["source_hash"]
        != old_representation_source["source_hash"]
    )


def test_user_triggered_refresh_with_research_sets_explicit_research_policy():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="New note with changed legal research context."),
    )

    refresh = service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
        include_research=True,
    )

    queued = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=refresh["summary_id"],
    )
    assert queued["research_policy"] == "refresh_research"
    assert queued["refresh_reason"] == "manual_research_refresh"


def test_user_triggered_refresh_is_idempotent_for_same_delta_and_previous_summary():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Changed note."),
    )

    first = service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    second = service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    assert first["summary_id"] == second["summary_id"]
    assert len(transport.messages) == 1


def test_status_reports_available_source_delta_without_marking_refresh_active():
    service, snapshot_repository, *_ = build_service()
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Changed note after summary."),
    )

    status = service.get_matter_ai_summary_status(business_id="business-1", matter_id=matter["matter_id"])

    assert status["refresh_status"] == "refresh_available"
    assert status["brief_source_status"] == "refresh_available"
    assert status["can_refresh"] is True
    assert status["source_change_types"] == ["lawyer_note"]


def test_status_treats_same_import_pending_order_pdf_as_initial_import_settling():
    service, snapshot_repository, *_ = build_service()
    matter = _matter_with_snapshot(service, snapshot_repository)
    _completed_base_summary(service, matter["matter_id"], source_manifest=_source_manifest())
    service.document_repository.documents["order-doc"] = _provider_order_document(
        document_id="order-doc",
        status="processing",
        chunks_count=0,
        source_snapshot_id="snapshot-base",
    )
    service.repository.update(
        "business-1",
        matter["matter_id"],
        {
            "linked_document_ids": ["order-doc"],
            "linked_document_links": [{"document_id": "order-doc", "role": "order"}],
        },
    )

    status = service.get_matter_ai_summary_status(business_id="business-1", matter_id=matter["matter_id"])
    stored_matter = service.repository.find_by_id("business-1", matter["matter_id"])

    assert status["refresh_status"] == "no_new_sources"
    assert status["brief_source_status"] == "initial_import_settling"
    assert status["can_refresh"] is False
    assert status["reviewable_source_delta_count"] == 0
    assert status["source_delta_summary"]["primary_change_type"] == "initial_import_settling"
    assert status["source_delta_summary"]["headline"] == "Court material is still being prepared."
    assert stored_matter["brief_source_status"] == "initial_import_settling"
    assert stored_matter["pending_brief_source_delta_count"] == 0


def test_status_treats_same_import_searchable_order_pdf_as_initial_import_material_ready():
    service, snapshot_repository, *_ = build_service()
    matter = _matter_with_snapshot(service, snapshot_repository)
    _completed_base_summary(service, matter["matter_id"], source_manifest=_source_manifest())
    service.document_repository.documents["order-doc"] = _provider_order_document(
        document_id="order-doc",
        status="processed",
        chunks_count=1,
        source_snapshot_id="snapshot-base",
    )
    service.repository.update(
        "business-1",
        matter["matter_id"],
        {
            "linked_document_ids": ["order-doc"],
            "linked_document_links": [{"document_id": "order-doc", "role": "order"}],
        },
    )

    status = service.get_matter_ai_summary_status(business_id="business-1", matter_id=matter["matter_id"])
    stored_matter = service.repository.find_by_id("business-1", matter["matter_id"])

    assert status["refresh_status"] == "initial_import_material_ready"
    assert status["brief_source_status"] == "initial_import_material_ready"
    assert status["can_refresh"] is True
    assert status["reviewable_source_delta_count"] == 1
    assert status["source_delta_summary"]["primary_change_type"] == "initial_import_material_ready"
    assert status["source_delta_summary"]["headline"] == "Court material is ready to include in the brief."
    assert stored_matter["brief_source_status"] == "initial_import_material_ready"
    assert stored_matter["pending_brief_source_delta_count"] == 1


def test_status_treats_later_user_document_as_normal_source_delta():
    service, snapshot_repository, *_ = build_service()
    matter = _matter_with_snapshot(service, snapshot_repository)
    _completed_base_summary(service, matter["matter_id"], source_manifest=_source_manifest())
    service.document_repository.documents["user-doc"] = {
        "document_id": "user-doc",
        "business_id": "business-1",
        "status": "processed",
        "chunks_count": 1,
        "content_sha256": "user-doc-content",
        "metadata": {"document_type": "uploaded_document"},
    }
    service.repository.update(
        "business-1",
        matter["matter_id"],
        {
            "linked_document_ids": ["user-doc"],
            "linked_document_links": [{"document_id": "user-doc", "role": "other"}],
        },
    )

    status = service.get_matter_ai_summary_status(business_id="business-1", matter_id=matter["matter_id"])

    assert status["refresh_status"] == "refresh_available"
    assert status["brief_source_status"] == "refresh_available"
    assert status["can_refresh"] is True
    assert status["source_delta_summary"]["primary_change_type"] == "source_added"


def test_research_recommendation_does_not_prompt_when_results_exist_but_manifest_is_missing():
    service, *_ = build_service()

    recommendation = service._research_recommendation(
        base_summary={
            "research_results": {"key_precedents": [{"title": "Existing authority"}]},
            "research_manifest": {},
        },
        source_delta={},
        full_manifest={},
    )

    assert recommendation["show_option"] is False
    assert recommendation["reason_codes"] == []


def test_legacy_import_boilerplate_note_removed_from_manifest_does_not_trigger_refresh():
    service, snapshot_repository, *_ = build_service()
    matter = _matter_with_snapshot(service, snapshot_repository, notes=SYSTEM_GENERATED_IMPORT_NOTE)
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_legacy_import_note_manifest_item(matter["matter_id"])]),
    )

    status = service.get_matter_ai_summary_status(business_id="business-1", matter_id=matter["matter_id"])

    assert status["refresh_status"] == "no_new_sources"
    assert status["brief_source_status"] == "clean"
    assert status["can_refresh"] is False
    assert status["reviewable_source_delta_count"] == 0
    assert status["source_change_types"] == []


def test_delta_aware_worker_sends_previous_summary_delta_and_reuses_existing_research():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        _ce_summary_response(research_results={}, research_manifest={})
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    base = _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Changed note for refresh."),
    )
    refresh = service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    completed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert completed["status"] == "completed"
    assert completed["generation_mode"] == "delta_aware_refresh"
    assert completed["base_summary_id"] == base["summary_id"]
    assert completed["research_results"] == base["research_results"]
    assert completed["research_manifest"] == base["research_manifest"]
    assert completed["brief_change_summary"]["update_scope"] == "material"
    assert service.repository.find_by_id("business-1", matter["matter_id"])["brief_source_status"] == "clean"
    call = next(
        item["payload"]
        for item in service.context_engine_adapter.calls
        if item["payload"]["metadata"]["operation"] == "legal_case_intelligence_brief"
    )
    assert call["active_tools"] == ["legal_case_intelligence_brief"]
    assert "matter_intelligence_packet.generation_mode" in call["query"]
    assert "source_context.source_delta" in call["query"]
    assert "withheld or absent provider fields as unknown" in call["query"]
    packet = call["metadata"]["matter_intelligence_packet"]
    assert packet["generation_mode"] == "delta_aware_refresh"
    assert packet["research_policy"] == "reuse_existing"
    assert packet["previous_summary"]["summary_id"] == base["summary_id"]
    assert packet["source_context"]["source_delta"]["lawyer_notes"]
    assert refresh["summary_id"] == completed["summary_id"]


def test_delta_aware_worker_queues_async_faithfulness_judge_after_completed_brief():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo",
        matter_ai_summary_ce_timeout_seconds=90,
        legal_intelligence_faithfulness_judge_timeout_seconds=17,
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        [
            _ce_summary_response(research_results={}, research_manifest={}),
            {
                "faithfulness_verdict": "minor_concerns",
                "findings": [
                    {
                        "finding_type": "missing_source_ref",
                        "section": "risk_flags",
                        "claim_text": "A risk flag lacked source refs.",
                        "source_support": "unclear",
                        "severity": "warning",
                        "source_refs_examined": [],
                        "reason": "Risk flags should cite source refs.",
                        "suggested_rule_template": "risk_flag_requires_source_ref",
                    }
                ],
                "judge_metadata": {"model": "unit-test", "tool_version": "1.0.0"},
            },
        ]
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Changed note for refresh."),
    )
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    completed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert completed["status"] == "completed"
    assert completed["model_metadata"]["legal_intelligence"]["judge_verdict"] is None
    assert len(transport.messages) == 2
    judge_message = transport.messages[1]["message"]
    assert judge_message["action"] == "observe_legal_matter_ai_summary"

    job = service.process_legal_intelligence_judge_message(judge_message)
    row = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=completed["summary_id"],
    )

    assert job["status"] == "completed"
    assert row["status"] == "completed"
    judge_call = service.context_engine_adapter.calls[-1]["payload"]
    assert judge_call["metadata"]["operation"] == "legal_case_intelligence_faithfulness_judge"
    assert judge_call["metadata"]["execution_policy"]["tool_stage_deadline_seconds"] == 17
    assert judge_call["metadata"]["execution_policy"]["tool_execution_timeout_seconds"] == 17
    assert transport.messages[0]["message_group_id"].startswith("legal-matter-summary:")
    assert transport.messages[1]["message_group_id"].startswith("legal-intelligence-judge:")
    assert row["model_metadata"]["legal_intelligence"]["judge_verdict"] == "minor_concerns"
    assert row["model_metadata"]["legal_intelligence"]["judge_finding_count"] == 1
    assert row["model_metadata"]["legal_intelligence"]["judge_metadata"]["model"] == "unit-test"
    assert (
        service.legal_intelligence_repository.observations[-1]["judge_findings"][0]["finding_type"]
        == "missing_source_ref"
    )
    assert service.legal_intelligence_repository.observations[-1]["judge_metadata"]["model"] == "unit-test"


def test_completed_summary_replay_does_not_create_duplicate_judge_job():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        _ce_summary_response(research_results={}, research_manifest={})
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter("business-1", matter["matter_id"], UpdateLegalMatterRequest(notes="Changed note."))
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    summary_message = transport.messages[0]["message"]

    first = service.process_matter_ai_summary_message(summary_message)
    second = service.process_matter_ai_summary_message(summary_message)

    assert first["status"] == "completed"
    assert second["status"] == "completed"
    assert len(service.legal_intelligence_judge_job_repository.jobs) == 1
    judge_messages = [
        message for message in transport.messages if message["message"]["action"] == "observe_legal_matter_ai_summary"
    ]
    assert len(judge_messages) == 1


def test_judge_worker_skips_job_for_superseded_completed_summary():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        [
            _ce_summary_response(research_results={}, research_manifest={}),
            {
                "faithfulness_verdict": "material_concerns",
                "findings": [],
                "judge_metadata": {"model": "unit-test"},
            },
        ]
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter("business-1", matter["matter_id"], UpdateLegalMatterRequest(notes="Changed note."))
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )
    completed = service.process_matter_ai_summary_message(transport.messages[0]["message"])
    newer_pending, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id="snapshot-base",
        summary_source_hash="newer-source-hash",
        summary_input_hash="newer-source-hash",
        generated_by="user-1",
        generation_mode="delta_aware_refresh",
        research_policy="reuse_existing",
    )
    service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=newer_pending["summary_id"],
        summary_sections=_base_summary_sections(),
        research_results={},
        research_manifest={},
        warnings=[],
        model_metadata={},
    )

    job = service.process_legal_intelligence_judge_message(transport.messages[1]["message"])
    old_row = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=completed["summary_id"],
    )

    assert job["status"] == "skipped"
    assert job["skip_reason"] == "superseded_by_newer_summary"
    assert old_row["status"] == "completed"
    assert len(service.context_engine_adapter.calls) == 1


def test_delta_aware_packet_capping_preserves_previous_summary_anchor():
    service, *_ = build_service()
    service.settings = LegalVerticalSettings(matter_ai_summary_intelligence_packet_max_chars=4200)
    matter = {
        "matter_id": "matter-1",
        "title": "Alpha v Beta",
        "cnr_number": "DLHC010001232026",
        "status": "PENDING",
    }
    normalized_payload = _normalized_payload("DLHC010001232026")
    normalized_payload["applications"] = [
        {
            "ia_number": f"IA-{index}",
            "particular": "Temporary injunction and related procedural narration " * 8,
            "filed_by": "Alpha",
            "source_ref": f"courtCaseData.interlocutoryApplications[{index}]",
        }
        for index in range(12)
    ]
    normalized_payload["filed_documents"] = [
        {
            "family": "filed_document",
            "record": {"name": f"Document {index}", "description": "Registry filing metadata " * 12},
            "source_ref": f"courtCaseData.filedDocuments[{index}]",
        }
        for index in range(12)
    ]
    previous_summary = {
        "summary_id": "summary-base",
        "completed_at": "2026-05-20T10:00:00Z",
        "generation_mode": "initial",
        "research_policy": "bounded_research",
        "summary_sections": {
            "case_overview": "Stable overview that should anchor the refreshed brief.",
            "current_status": "Stable status.",
        },
    }

    packet = service._build_matter_intelligence_packet(
        matter=matter,
        normalized_payload=normalized_payload,
        generation_mode="delta_aware_refresh",
        research_policy="reuse_existing",
        source_context={
            "source_delta": {"lawyer_notes": [{"change_type": "content_changed"}]},
            "matter_source_packet": {"sources": [{"content": "source detail " * 80} for _ in range(8)]},
        },
        previous_summary=previous_summary,
    )

    assert packet["truncated"] is True
    assert packet["previous_summary"]["summary_id"] == "summary-base"
    assert packet["previous_summary"]["summary_sections"]
    assert "previous_summary.summary_sections" not in packet.get("truncated_sections", [])


def test_matter_intelligence_packet_preserves_application_posture_from_normalized_payload():
    service, *_ = build_service()
    normalized_payload = _normalized_payload("HBHC010488462023")
    normalized_payload["timeline_events"] = [
        {
            "title": "Disposed",
            "event_date": "2023-09-27",
            "description": "Before: ABHINAND KUMAR SHAVILI , ANIL KUMAR JUKANTI",
            "source_ref": "hearing_history:2023-09-27:fd6f1f5a4bb8:1",
            "source_order_ids": ["order-1.pdf"],
        }
    ]
    normalized_payload["orders"] = [
        {
            "order_id": "order-1.pdf",
            "title": "Final Order",
            "order_date": "2023-09-27",
            "source_ref": "orders[0]",
        }
    ]
    normalized_payload["applications"] = [
        {
            "ia_number": "IA/1/2023 Classification : Suspension Petition",
            "particular": "Suspension Petition",
            "filed_by": "Telangana State Public Service Commission",
            "filing_date": "2023-09-25",
            "status": "Disposed",
            "remark": "27-09-2023",
            "source_ref": "courtCaseData.interlocutoryApplications[0]",
        }
    ]

    packet = service._build_matter_intelligence_packet(
        matter={
            "matter_id": "matter-1",
            "title": "Telangana State Public Service Commission vs B. Prashanth",
            "cnr_number": "HBHC010488462023",
            "status": "disposed",
        },
        normalized_payload=normalized_payload,
        generation_mode="initial",
        research_policy="reuse_existing",
    )

    application_posture = packet["procedural_posture"]["application_posture"]

    assert application_posture["applications_total"] == 1
    assert application_posture["latest_pending_or_recent_application"]["ia_number"].startswith("IA/1/2023")
    assert packet["provider_evidence"]["applications"][0]["particular"] == "Suspension Petition"
    assert packet["source_limits"]["applications_total"] == 1


def test_delta_aware_worker_with_research_runs_provider_research_before_summary():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        [
            {
                "research_results": {
                    "key_precedents": [{"title": "Fresh Authority", "provider": "indian_kanoon"}],
                    "authority_refs": ["Fresh Authority, Indian Kanoon"],
                },
                "research_manifest": {"policy": "refresh_research", "provider": "indian_kanoon"},
            },
            _ce_summary_response(research_results={}, research_manifest={}),
        ]
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Changed note that merits new legal research."),
    )
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
        include_research=True,
    )

    completed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert completed["status"] == "completed"
    assert completed["research_results"]["key_precedents"][0]["title"] == "Fresh Authority"
    research_call = service.context_engine_adapter.calls[0]["payload"]
    summary_call = service.context_engine_adapter.calls[1]["payload"]
    assert research_call["active_tools"] == [
        "legal_research_query_builder",
        "legal_authority_search",
        "precedent_research",
    ]
    assert research_call["metadata"]["operation"] == "legal_case_intelligence_research"
    assert summary_call["active_tools"] == ["legal_case_intelligence_brief"]
    packet = summary_call["metadata"]["matter_intelligence_packet"]
    assert packet["current_research"]["research_results"]["key_precedents"][0]["title"] == "Fresh Authority"


def test_delta_aware_worker_with_research_fails_when_research_provider_fails():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        {
            "status": "failed",
            "warnings": [{"code": "LEGAL_RESEARCH_PROVIDER_FAILED", "message": "Provider unavailable"}],
        }
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Changed note that merits new legal research."),
    )
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
        include_research=True,
    )

    failed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert failed["status"] == "failed"
    assert failed["failure_reason"] == "Legal authority research failed"
    assert len(service.context_engine_adapter.calls) == 1


def test_delta_aware_worker_with_research_fails_when_research_returns_no_artifacts():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _SummaryContextEngineAdapter({})
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Changed note that merits new legal research."),
    )
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
        include_research=True,
    )

    failed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert failed["status"] == "failed"
    assert failed["failure_reason"] == "Legal authority research returned no usable artifacts"
    assert failed["warnings"][0]["code"] == "LEGAL_MATTER_INTELLIGENCE_RESEARCH_EMPTY"
    assert len(service.context_engine_adapter.calls) == 1


def test_research_response_distinguishes_no_authorities_from_provider_failure():
    service, *_ = build_service()

    research = service._research_from_ce_response(
        {
            "structured_data": {
                "status": "failed",
                "artifact_outputs": {
                    "authority_results": {
                        "status": "no_results",
                        "query": {
                            "primary_query": '"criminal case" "SHO PS Mulug"',
                            "alternative_queries": ['"criminal case" Mulug'],
                            "court_level": "district_court",
                            "result_limit": 5,
                        },
                        "provider_metadata": {
                            "provider": "indian_kanoon",
                            "queries_attempted": ['"criminal case" "SHO PS Mulug"'],
                        },
                        "results": [],
                        "warnings": [
                            {"code": "NO_RESULTS", "message": "No legal authority results were returned"}
                        ],
                    }
                },
            }
        }
    )

    assert research["warnings"] == [
        {
            "code": "LEGAL_MATTER_INTELLIGENCE_RESEARCH_NO_AUTHORITIES",
            "message": "Legal authority research returned no usable authorities for this brief run.",
        }
    ]
    assert research["research_manifest"] == {
        "provider": "indian_kanoon",
        "status": "no_results",
        "result_count": 0,
        "reason": "no_authorities",
        "query": {
            "primary_query": '"criminal case" "SHO PS Mulug"',
            "alternative_queries": ['"criminal case" Mulug'],
            "court_level": "district_court",
            "result_limit": 5,
        },
        "queries_attempted": ['"criminal case" "SHO PS Mulug"'],
        "warning_codes": [
            "NO_RESULTS",
            "LEGAL_MATTER_INTELLIGENCE_RESEARCH_NO_AUTHORITIES",
        ],
    }
    assert service._research_failure_reason(research) == (
        "Legal authority research returned no usable authorities"
    )


def test_delta_aware_worker_with_research_keeps_failed_brief_separate_from_successful_research():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        [
            {
                "research_results": {
                    "key_precedents": [{"title": "Fresh Authority", "provider": "indian_kanoon"}],
                    "authority_refs": ["Fresh Authority, Indian Kanoon"],
                },
                "research_manifest": {"policy": "refresh_research", "provider": "indian_kanoon"},
            },
            {"matter_ai_summary": {"summary_sections": {}}},
        ]
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Changed note that merits new legal research."),
    )
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
        include_research=True,
    )

    failed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert failed["status"] == "failed"
    assert failed["failure_reason"] == "matter_ai_summary.summary_sections is required"
    assert failed["research_results"] == {}
    assert failed["research_manifest"] == {}
    assert failed["model_metadata"]["research_stage"] == "completed"
    assert failed["model_metadata"]["research_status"] == "unknown"
    assert failed["model_metadata"]["research_manifest"]["provider"] == "indian_kanoon"
    assert failed["model_metadata"]["research_results_hash"]
    assert failed["model_metadata"]["schema_recovery"]["status"] == "unrecoverable"
    assert failed["model_metadata"]["schema_recovery"]["full_generation_attempts"] == 2
    assert failed["model_metadata"]["schema_recovery"]["repair_attempts"] == 0
    assert failed["model_metadata"]["schema_recovery"]["error_codes"] == [
        "empty_summary_sections",
        "empty_summary_sections",
    ]
    assert len(service.context_engine_adapter.calls) == 3
    assert service.repository.find_by_id("business-1", matter["matter_id"])["brief_source_status"] != "clean"


def test_delta_aware_worker_recovers_top_level_summary_sections_without_repair_tool():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        {
            "summary_sections": _base_summary_sections(),
            "warnings": [],
            "brief_change_summary": {"update_scope": "none", "headline": "No material changes."},
        }
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter("business-1", matter["matter_id"], UpdateLegalMatterRequest(notes="Changed note."))
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    completed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert completed["status"] == "completed"
    assert completed["summary_sections"]["case_overview"] == "Stable overview"
    assert completed["model_metadata"]["schema_recovery"]["status"] == "deterministic_recovered"
    assert completed["warnings"] == []
    assert all(
        call["payload"]["active_tools"] == ["legal_case_intelligence_brief"]
        for call in service.context_engine_adapter.calls
    )


def test_delta_aware_worker_uses_minimal_context_schema_repair_for_malformed_useful_content():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    malformed = {
        "matter_ai_summary": {
            "headline": "Alpha v Beta remains pending after the changed lawyer note."
        }
    }
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        [
            malformed,
            malformed,
            {
                "schema_repair": {
                    "repair_status": "repaired",
                    "matter_ai_summary": {
                        "summary_sections": _base_summary_sections(),
                        "warnings": [],
                        "brief_change_summary": {"update_scope": "none", "headline": "No material changes."},
                        "research_results": {},
                        "research_manifest": {},
                        "model_metadata": {},
                    },
                }
            },
        ]
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter("business-1", matter["matter_id"], UpdateLegalMatterRequest(notes="Changed note."))
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    completed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    repair_call = service.context_engine_adapter.calls[2]["payload"]
    repair_packet = repair_call["metadata"]["schema_repair_packet"]
    assert completed["status"] == "completed"
    assert completed["model_metadata"]["schema_recovery"]["status"] == "llm_recovered"
    assert completed["model_metadata"]["ce_request_id"] == service.context_engine_adapter.calls[2]["request_id"]
    assert completed["model_metadata"]["ce_logical_run_id"].startswith("legal-matter-intelligence-brief-")
    assert repair_call["active_tools"] == ["legal_case_intelligence_schema_repair"]
    assert len(service.context_engine_adapter.calls[2]["request_id"]) <= 100
    assert repair_call["request_id"] == service.context_engine_adapter.calls[2]["request_id"]
    assert len(repair_call["request_id"]) <= 100
    assert "court_record_facts" not in repair_packet
    assert "source_context" not in repair_packet
    assert "previous_summary" not in repair_packet
    assert repair_packet["schema_error_code"] == "wrong_summary_sections_type"


def test_delta_aware_worker_does_not_repair_generic_placeholder_content():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    malformed = {
        "matter_ai_summary": {
            "headline": "Could not determine from returned content."
        }
    }
    service.context_engine_adapter = _SummaryContextEngineAdapter([malformed, malformed])
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter("business-1", matter["matter_id"], UpdateLegalMatterRequest(notes="Changed note."))
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    failed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert failed["status"] == "failed"
    assert failed["model_metadata"]["schema_recovery"]["repair_attempts"] == 0
    assert len(service.context_engine_adapter.calls) == 2


def test_delta_aware_worker_records_unrecoverable_schema_repair_attempt():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    malformed = {
        "matter_ai_summary": {
            "headline": "Alpha v Beta remains pending after the changed lawyer note."
        }
    }
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        [
            malformed,
            malformed,
            {
                "schema_repair": {
                    "repair_status": "unrecoverable",
                    "matter_ai_summary": {
                        "summary_sections": {},
                        "brief_change_summary": {},
                        "research_results": {},
                        "research_manifest": {},
                        "warnings": [],
                        "model_metadata": {},
                    },
                    "repair_notes": ["No useful matter-specific sections were present."],
                }
            },
        ]
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter("business-1", matter["matter_id"], UpdateLegalMatterRequest(notes="Changed note."))
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    failed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    repair_call = service.context_engine_adapter.calls[2]["payload"]
    assert failed["status"] == "failed"
    assert repair_call["active_tools"] == ["legal_case_intelligence_schema_repair"]
    assert len(service.context_engine_adapter.calls[2]["request_id"]) <= 100
    assert repair_call["request_id"] == service.context_engine_adapter.calls[2]["request_id"]
    assert len(repair_call["request_id"]) <= 100
    assert failed["model_metadata"]["schema_recovery"]["status"] == "unrecoverable"
    assert failed["model_metadata"]["schema_recovery"]["full_generation_attempts"] == 2
    assert failed["model_metadata"]["schema_recovery"]["repair_attempts"] == 1
    assert failed["model_metadata"]["schema_recovery"]["repair_method"] == "llm_schema_repair"
    assert failed["model_metadata"]["schema_recovery"]["error_codes"] == [
        "wrong_summary_sections_type",
        "wrong_summary_sections_type",
    ]
    assert failed["model_metadata"]["schema_attempts"][0]["request_id"]
    assert len(failed["model_metadata"]["schema_attempts"][0]["request_id"]) <= 100


def test_delta_aware_worker_preserves_recovery_metadata_when_repair_shape_is_still_invalid():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    malformed = {
        "matter_ai_summary": {
            "headline": "Alpha v Beta remains pending after the changed lawyer note."
        }
    }
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        [
            malformed,
            malformed,
            {
                "schema_repair": {
                    "repair_status": "repaired",
                    "matter_ai_summary": {
                        "summary_sections": {},
                        "brief_change_summary": {},
                        "research_results": {},
                        "research_manifest": {},
                        "warnings": [],
                        "model_metadata": {},
                    },
                    "repair_notes": ["Returned repaired status with no useful sections."],
                }
            },
        ]
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter("business-1", matter["matter_id"], UpdateLegalMatterRequest(notes="Changed note."))
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    failed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert failed["status"] == "failed"
    assert failed["model_metadata"]["schema_recovery"]["status"] == "unrecoverable"
    assert failed["model_metadata"]["schema_recovery"]["repair_attempts"] == 1
    assert failed["model_metadata"]["schema_recovery"]["error_codes"] == [
        "wrong_summary_sections_type",
        "wrong_summary_sections_type",
        "empty_summary_sections",
    ]


def test_delta_aware_worker_ignores_completion_when_run_is_superseded_during_ce_call():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Changed note while another refresh is possible."),
    )
    refresh = service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    def supersede_after_ce_return(**_kwargs):
        service.matter_ai_summary_repository.mark_superseded(
            business_id="business-1",
            summary_id=refresh["summary_id"],
        )

    service.context_engine_adapter = _CallbackContextEngineAdapter(
        _ce_summary_response(research_results={}, research_manifest={}),
        after_call=supersede_after_ce_return,
    )

    completed = service.process_matter_ai_summary_message(transport.messages[0]["message"])
    row = service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=refresh["summary_id"],
    )

    assert completed is None
    assert row["status"] == "superseded"
    assert row["summary_sections"] == {}
    assert service.repository.find_by_id("business-1", matter["matter_id"])["brief_source_status"] != "clean"


def test_delta_aware_worker_stores_no_material_change_when_ce_reports_none():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        _ce_summary_response(
            summary_sections=_base_summary_sections(),
            brief_change_summary={
                "update_scope": "none",
                "headline": "No material changes.",
                "changed_sections": [],
                "preserved_sections": ["case_overview", "current_status"],
                "change_log": [],
            },
        )
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Changed note."),
    )
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    completed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert completed["status"] == "completed"
    assert completed["brief_change_summary"]["update_scope"] == "none"
    assert completed["summary_sections"]["case_overview"] == "Stable overview"


def test_delta_aware_worker_does_not_hide_new_hearing_outcome_source_as_no_change():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        _ce_summary_response(
            summary_sections=_base_summary_sections(),
            brief_change_summary={
                "update_scope": "none",
                "headline": "No material changes.",
                "changed_sections": [],
                "preserved_sections": ["case_overview", "current_status"],
                "change_log": [],
            },
        )
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(service, matter["matter_id"])
    service.log_hearing_outcome(
        "business-1",
        matter["matter_id"],
        LogLegalHearingOutcomeRequest(
            hearing_date="2026-05-04",
            outcome="Court directed respondent to file counter.",
            next_date="2026-05-20",
            directions=[],
        ),
        created_by="user-1",
    )
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    completed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert completed["status"] == "completed"
    assert completed["brief_change_summary"]["update_scope"] == "minor"
    assert completed["brief_change_summary"]["headline"] == "Hearing outcome source included in refreshed brief."
    assert completed["brief_change_summary"]["changed_sections"] == ["source_refs"]


def test_delta_aware_worker_fills_partial_brief_change_summary_metadata():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _SummaryContextEngineAdapter(
        _ce_summary_response(
            summary_sections=_base_summary_sections(),
            brief_change_summary={"headline": "Model only returned a headline."},
        )
    )
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Changed note."),
    )
    service.request_matter_intelligence_brief_refresh(
        business_id="business-1",
        matter_id=matter["matter_id"],
        generated_by="user-1",
    )

    completed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert completed["status"] == "completed"
    assert completed["brief_change_summary"]["headline"] == "Model only returned a headline."
    assert completed["brief_change_summary"]["update_scope"] == "material"
    assert completed["brief_change_summary"]["changed_sections"]
    assert "change_log" in completed["brief_change_summary"]


def test_refresh_without_queue_or_local_worker_fails_visibly_not_pending_forever():
    service, snapshot_repository, *_ = build_service()
    service.settings = LegalVerticalSettings(matter_ai_summary_local_worker_enabled=False)
    matter = _matter_with_snapshot(service, snapshot_repository, notes="Original note.")
    _completed_base_summary(
        service,
        matter["matter_id"],
        source_manifest=_source_manifest(notes=[_note_manifest_item(matter["matter_id"], "Original note.")]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="New lawyer note after summary."),
    )

    refresh = service.request_matter_intelligence_brief_refresh(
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


def test_worker_timeout_marks_summary_failed_without_partial_brief():
    service, snapshot_repository, *_ = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport
    service.context_engine_adapter = _TimeoutContextEngineAdapter()
    matter = _matter_with_snapshot(service, snapshot_repository)
    summary = service.request_matter_ai_summary_generation(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-base",
        normalized_payload=_normalized_payload("DLHC010001232026"),
        generated_by="user-1",
    )

    failed = service.process_matter_ai_summary_message(transport.messages[0]["message"])

    assert failed["summary_id"] == summary["summary_id"]
    assert failed["status"] == "failed"
    assert failed["summary_sections"] == {}
    assert "timed out" in failed["failure_reason"].lower()


def _matter_with_snapshot(service, snapshot_repository, *, notes: str = "") -> dict:
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Alpha v Beta",
            court_name="Delhi High Court",
            client_name="Alpha",
            opponent_name="Beta",
            notes=notes,
            cnr_number="DLHC010001232026",
        ),
    )
    snapshot_repository.create_snapshot(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-base",
        provider="ecourts_india",
        request_kind="import_cnr_preview",
        cnr_number="DLHC010001232026",
        raw_payload=None,
        normalized_payload=_normalized_payload("DLHC010001232026"),
        provider_transport={"import_freshness": "refreshed_case_detail"},
    )
    service.repository.update(
        "business-1",
        matter["matter_id"],
        {
            "import_snapshot_id": "snapshot-base",
            "last_refresh_snapshot_id": "snapshot-base",
            "last_diffed_court_snapshot_id": "snapshot-base",
        },
    )
    service.matter_source_ledger_repository.upsert_entry(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_type="court_snapshot",
        source_id="snapshot-base",
        source_hash="source-hash-base",
        change_relevant_hash="source-hash-base",
        fingerprint_version="legal_brief_source_fingerprint_v1",
        title="Court source snapshot",
    )
    return service.repository.find_by_id("business-1", matter["matter_id"])


def _completed_base_summary(service, matter_id: str, *, source_manifest: dict | None = None) -> dict:
    source_manifest = source_manifest or _source_manifest()
    summary, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter_id,
        source_snapshot_id="snapshot-base",
        summary_source_hash="source-hash-base",
        generated_by="user-1",
        generation_mode="initial",
        research_policy="bounded_research",
        summary_input_hash="source-hash-base",
        source_manifest=source_manifest,
    )
    return service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=summary["summary_id"],
        summary_sections=_base_summary_sections(),
        research_results={"key_precedents": [{"title": "Stable authority"}]},
        research_manifest={"policy": "bounded_research", "queries": ["limitation"]},
        warnings=[],
        model_metadata={"model_name": "unit-test-initial"},
        source_manifest=source_manifest,
        brief_change_summary={
            "update_scope": "initial",
            "headline": "Initial matter intelligence brief generated.",
            "changed_sections": [],
            "preserved_sections": [],
            "change_log": [],
        },
    )


def _normalized_payload(cnr_number: str) -> dict:
    return {
        "court_record_facts": {
            "title": "Alpha v Beta",
            "cnr_number": cnr_number,
            "court_name": "Delhi High Court",
            "case_type": "CS",
            "case_type_label": "Civil Suit",
            "case_status": "PENDING",
            "petitioners": ["Alpha"],
            "respondents": ["Beta"],
            "filing_number": "F-1",
            "registration_date": "2026-01-01",
            "next_date": "2026-06-15",
            "advocates": [],
            "judges": [],
        },
        "timeline_events": [{"title": "Filing", "event_date": "2026-01-01", "source_ref": "event-0"}],
        "orders": [{"title": "Initial order", "order_date": "2026-01-02"}],
        "obligation_candidates": [],
        "change_signals": [],
        "source_index": {},
        "quality": {},
        "normalized_at": datetime.now(timezone.utc).isoformat(),
    }


def _base_summary_sections() -> dict:
    return {
        "case_overview": "Stable overview",
        "current_status": "Stable status",
        "key_issues": ["Maintainability"],
        "precedent_summary": "Stable precedents",
        "risk_flags": [],
        "lawyer_attention_points": [],
        "source_refs": [],
    }


def _ce_summary_response(
    *,
    summary_sections: dict | None = None,
    research_results: dict | None = None,
    research_manifest: dict | None = None,
    brief_change_summary: dict | None = None,
) -> dict:
    sections = summary_sections or {
        "case_overview": "Updated overview anchored to the changed source.",
        "current_status": "Stable status",
        "key_issues": ["Maintainability"],
        "precedent_summary": "Stable precedents",
        "risk_flags": [],
        "lawyer_attention_points": ["Review the changed hearing note."],
        "source_refs": [],
    }
    return {
        "matter_ai_summary": {
            "summary_sections": sections,
            "research_results": research_results if research_results is not None else {"key_precedents": []},
            "research_manifest": research_manifest if research_manifest is not None else {"policy": "reuse_existing"},
            "brief_change_summary": brief_change_summary
            or {
                "update_scope": "material",
                "headline": "1 section updated.",
                "changed_sections": ["case_overview"],
                "preserved_sections": ["current_status"],
                "change_log": [
                    {
                        "section": "case_overview",
                        "operation": "updated",
                        "reason": "Lawyer note changed after the previous brief.",
                    }
                ],
            },
            "warnings": [],
        },
        "model_name": "unit-test-summary-model",
        "tokens_used": 321,
    }


def _source_manifest(
    *,
    documents: list[dict] | None = None,
    notes: list[dict] | None = None,
    hearing_outcomes: list[dict] | None = None,
    representation_context: list[dict] | None = None,
) -> dict:
    return {
        "court_snapshot": {
            "source_id": "snapshot-base",
            "source_type": "court_snapshot",
            "source_hash": "source-hash-base",
            "change_relevant_hash": "source-hash-base",
            "fingerprint_version": "legal_brief_source_fingerprint_v1",
            "title": "Court source snapshot",
        },
        "representation_context": representation_context or [],
        "documents": documents or [],
        "notes": notes or [],
        "hearing_outcomes": hearing_outcomes or [],
    }


def _provider_order_document(
    *,
    document_id: str,
    status: str,
    chunks_count: int,
    source_snapshot_id: str,
) -> dict:
    return {
        "document_id": document_id,
        "business_id": "business-1",
        "status": status,
        "chunks_count": chunks_count,
        "content_sha256": f"{document_id}-content",
        "metadata": {
            "document_type": "court_order",
            "source": "provider_auto_download",
            "source_origin": "provider_import",
            "legal_source_origin": "provider_import",
            "source_provider": "ecourts_india",
            "source_snapshot_id": source_snapshot_id,
            "import_snapshot_id": source_snapshot_id,
            "source_material_phase": "initial_import",
            "source_order_id": f"{document_id}-order",
        },
    }


def _representation_context(*, represented_side: str, selected: list[tuple[str, int, str]]) -> dict:
    return {
        "source": "court_record_selection",
        "status": "confirmed",
        "represented_side": represented_side,
        "selection_mode": "single" if len(selected) == 1 else "multiple",
        "represented_parties": [
            {
                "party_ref": party_ref,
                "side": represented_side,
                "ordinal": ordinal,
                "name": name,
            }
            for party_ref, ordinal, name in selected
        ],
        "display": {
            "client_name": ", ".join(name for _party_ref, _ordinal, name in selected),
            "client_role": represented_side,
            "opponent_name": "Alpha" if represented_side == "respondent" else "Beta One",
        },
        "source_snapshot_id": "snapshot-base",
        "version": "legal_representation_context_v1",
        "metadata": {"party_count_on_represented_side": 2},
    }


def _note_manifest_item(matter_id: str, text: str) -> dict:
    return LegalBriefSourceFingerprintBuilder().note_fingerprint(matter={"matter_id": matter_id, "notes": text})


def _legacy_import_note_manifest_item(matter_id: str) -> dict:
    return {
        "source_type": "lawyer_note",
        "source_id": f"matter:{matter_id}:notes",
        "title": "Matter notes",
        "source_hash": "legacy-import-note",
        "change_relevant_hash": "legacy-import-note",
        "fingerprint_version": "legal_brief_source_fingerprint_v1",
        "metadata": {"text_excerpt": SYSTEM_GENERATED_IMPORT_NOTE},
    }
