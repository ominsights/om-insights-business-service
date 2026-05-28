from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.verticals.legal.dependencies import LegalScope, get_legal_container, get_legal_scope
from api.verticals.legal.router import router
from models.verticals.legal import CreateLegalMatterRequest
from tests.verticals.legal.test_import_service import build_service


def test_latest_matter_intelligence_returns_completed_brief_without_patch_internals():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    pending, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id="snapshot-1",
        source_normalized_hash="source-hash",
        generated_by="user-1",
        source_manifest={
            "court_snapshot": None,
            "documents": [],
            "notes": [],
        },
    )
    service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=pending["summary_id"],
        summary_sections={
            "one_line_takeaway": "Arguments are next. Objections and order file need checking first.",
            "current_status": "Listed for arguments on 10 May 2026.",
            "client_position": "For Alpha, limitation proof should be checked before final arguments.",
            "case_overview": "Recovery dispute between Alpha and Beta.",
            "key_issues": [
                {
                    "label": "Proof of debt",
                    "text": "Debt documents should tie back to the plaint.",
                    "display_rank": 2,
                    "source_refs": [{"label": "Plaint", "url": "https://example.test/plaint"}],
                },
                {
                    "label": "Limitation",
                    "text": "Limitation material should be verified first.",
                    "display_rank": 1,
                    "source_refs": [{"label": "Limitation note", "url": "https://example.test/limitation"}],
                },
            ],
            "missing_materials": [
                {
                    "label": "Latest objections",
                    "detail": "Confirm whether objections were filed after the last order.",
                    "severity": "medium",
                }
            ],
            "precedent_summary": "Provider-backed authorities need lawyer verification before relying.",
            "risk_flags": [
                {
                    "label": "Limitation check",
                    "detail": "Verify filing date against limitation material.",
                    "severity": "high",
                    "why_it_matters": "Limitation can defeat the claim even when debt documents exist.",
                    "source_refs": [{"label": "Plaint", "url": "https://example.test/plaint"}],
                }
            ],
            "lawyer_attention_points": ["Check latest order before next date."],
            "authority_cards": [
                {
                    "title": "Dashrath Rupsingh Rathod v State of Maharashtra",
                    "citation": "(2014) 9 SCC 129",
                    "court": "Supreme Court",
                    "ratio": "Territorial jurisdiction depends on where the cheque is dishonoured.",
                    "applies_to_matter": "Use this to verify whether the chosen court matches the dishonour branch.",
                    "provider": "Indian Kanoon",
                    "display_rank": 2,
                    "source_url": "https://indiankanoon.org/doc/example/",
                },
                {
                    "title": "C.C. Alavi Haji v Palapetty Muhammed",
                    "citation": "(2007) 6 SCC 555",
                    "court": "Supreme Court",
                    "ratio": "Notice service proof depends on available postal material.",
                    "applies_to_matter": "Use this while checking whether service proof is enough.",
                    "provider": "Indian Kanoon",
                    "display_rank": 1,
                    "source_url": "javascript:alert(1)",
                }
            ],
            "source_refs": [{"type": "uploaded_document", "source_id": "doc-1", "label": "Plaint"}],
        },
        research_results={"key_precedents": [{"title": "A v B"}]},
        warnings=[{"message": "Verify authorities before relying."}],
        model_metadata={"model_name": "unit-test"},
        patch_history=[{"operation": "upsert"}],
    )

    response = service.get_matter_ai_summary_latest(business_id="business-1", matter_id=matter["matter_id"])

    assert response["status"]["run_status"] == "completed"
    assert response["brief"]["one_line_takeaway"] == (
        "Arguments are next. Objections and order file need checking first."
    )
    assert response["brief"]["current_position"] == "Listed for arguments on 10 May 2026."
    assert response["brief"]["client_position"] == (
        "For Alpha, limitation proof should be checked before final arguments."
    )
    assert response["brief"]["key_issues"][0]["label"] == "Limitation"
    assert response["brief"]["key_issues"][0]["source_url"] == "https://example.test/limitation"
    assert response["brief"]["risks_to_watch"][0]["label"] == "Limitation check"
    assert response["brief"]["risks_to_watch"][0]["why_it_matters"] == (
        "Limitation can defeat the claim even when debt documents exist."
    )
    assert response["brief"]["risks_to_watch"][0]["source_label"] == "Plaint"
    assert response["brief"]["risks_to_watch"][0]["source_url"] == "https://example.test/plaint"
    assert response["brief"]["missing_materials"][0]["label"] == "Latest objections"
    assert response["brief"]["authority_cards"][0]["title"] == "C.C. Alavi Haji v Palapetty Muhammed"
    assert response["brief"]["authority_cards"][0]["citation"] == "(2007) 6 SCC 555"
    assert response["brief"]["authority_cards"][0]["source_url"] is None
    assert response["brief"]["authority_cards"][1]["source_url"] == "https://indiankanoon.org/doc/example/"
    assert response["brief"]["authorities_to_verify"][0]["label"] == "A v B"
    assert response["brief"]["checked_material_summary"] == ["1 uploaded file"]
    assert response["brief"]["sources_checked"][0]["label"] == "Plaint"
    assert response["brief"]["change_log"] == []
    assert response["brief"]["change_summary"]["total_changes"] == 0
    assert "patch_history" not in response["brief"]
    assert "model_metadata" not in response["brief"]
    assert response["refresh"]["refresh_mode"] == "no_new_sources"


def test_matter_intelligence_sources_infer_manifest_source_types_and_dedupe_documents():
    service, *_ = build_service()

    sources = service._matter_intelligence_sources(
        {
            "source_refs": [
                {
                    "type": "uploaded_document",
                    "source_id": "doc-1",
                    "label": "Plaint",
                    "url": "/documents/doc-1",
                }
            ]
        },
        {
            "court_snapshot": {"source_id": "snapshot-1", "title": "Court source snapshot"},
            "documents": [{"source_id": "doc-1", "title": "Plaint"}],
            "notes": [{"source_id": "matter-1:notes", "title": "Matter notes"}],
        },
    )

    by_label = {source.label: source for source in sources}
    assert by_label["Court source snapshot"].type == "court_snapshot"
    assert by_label["Plaint"].type == "uploaded_document"
    assert by_label["Matter notes"].type == "lawyer_note"
    assert [source.source_id for source in sources].count("doc-1") == 1


def test_latest_matter_intelligence_exposes_lawyer_facing_change_record_without_patch_history():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id="snapshot-1",
        source_normalized_hash="source-hash",
        generated_by="user-1",
        generation_mode="enrichment",
        summary_input_hash="enrichment-hash",
        base_summary_id="summary-base",
        source_delta_hash="delta-hash",
        refresh_reason="summary_enrichment",
        source_manifest={
            "documents": [{"source_id": "doc-1", "source_type": "uploaded_document", "title": "Reply.pdf"}],
            "notes": [],
        },
    )
    service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=base["summary_id"],
        summary_sections={
            "case_overview": "Recovery dispute between Alpha and Beta.",
            "precedent_summary": "Existing authorities were preserved.",
            "current_status": "Pending for arguments.",
            "risk_flags": [
                {
                    "stable_key": "risk-costs",
                    "label": "Costs risk",
                    "detail": "Reply delay may attract costs.",
                    "severity": "medium",
                    "source_refs": [{"type": "uploaded_document", "source_id": "doc-1", "label": "Reply.pdf"}],
                    "change_status": "new",
                    "change_reason": "New uploaded reply mentions delay.",
                    "changed_at": "2026-05-25T12:00:00+00:00",
                    "display_rank": 1,
                },
                {
                    "stable_key": "risk-limitation",
                    "label": "Limitation risk",
                    "detail": "Older limitation risk remains visible for audit.",
                    "severity": "low",
                    "resolution_status": "resolved",
                    "resolved_reason": "Latest court order records delay condonation.",
                    "resolved_at": "2026-05-25T12:05:00+00:00",
                    "resolved_source_refs": [
                        {"type": "court_snapshot", "source_id": "snapshot-1", "label": "Court snapshot"}
                    ],
                    "change_status": "resolved",
                    "display_rank": 2,
                },
            ],
        },
        research_results={"key_precedents": [{"title": "A v B"}]},
        warnings=[],
        model_metadata={"raw_response_status": "completed"},
        change_log=[
            {
                "section": "risk_flags",
                "operation": "upsert",
                "stable_key": "risk-costs",
                "reason": "New uploaded reply mentions delay.",
                "source_refs": [{"type": "uploaded_document", "source_id": "doc-1", "label": "Reply.pdf"}],
            }
        ],
        patch_history=[{"status": "accepted", "operation": {"operation": "upsert"}}],
    )

    response = service.get_matter_ai_summary_latest(business_id="business-1", matter_id=matter["matter_id"])

    assert response["brief"]["generation_mode"] == "enrichment"
    assert response["brief"]["change_summary"]["total_changes"] == 1
    assert response["brief"]["change_summary"]["risk_changes"] == 1
    assert response["brief"]["change_summary"]["stable_sections_preserved"] == [
        "case_overview",
        "precedent_summary",
        "research_results",
    ]
    assert response["brief"]["change_log"][0]["reason"] == "New uploaded reply mentions delay."
    assert response["brief"]["risks_to_watch"][0]["change_status"] == "new"
    assert response["brief"]["risks_to_watch"][0]["change_reason"] == "New uploaded reply mentions delay."
    assert response["brief"]["risks_to_watch"][1]["resolution_status"] == "resolved"
    assert response["brief"]["risks_to_watch"][1]["resolved_reason"] == "Latest court order records delay condonation."
    assert "patch_history" not in response["brief"]
    assert "model_metadata" not in response["brief"]


def test_latest_matter_intelligence_explains_no_safe_enrichment_changes():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    pending, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id="snapshot-1",
        source_normalized_hash="source-hash",
        generated_by="user-1",
        generation_mode="enrichment",
        summary_input_hash="enrichment-hash",
        base_summary_id="summary-base",
        source_delta_hash="delta-hash",
        refresh_reason="summary_enrichment",
        source_manifest={},
    )
    service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=pending["summary_id"],
        summary_sections={"case_overview": "Existing brief kept unchanged."},
        research_results={},
        warnings=[],
        model_metadata={"raw_response_status": "no_source_backed_changes"},
        change_log=[],
        patch_history=[{"status": "rejected", "reason": "No direct source-backed change"}],
    )

    response = service.get_matter_ai_summary_latest(business_id="business-1", matter_id=matter["matter_id"])

    assert response["brief"]["change_summary"]["no_safe_changes"] is True
    assert response["brief"]["change_summary"]["no_safe_changes_message"] == (
        "Reviewed the new source material. No safe source-backed summary changes were found."
    )
    assert response["brief"]["change_summary"]["total_changes"] == 0
    assert "patch_history" not in response["brief"]


def test_latest_matter_intelligence_keeps_completed_brief_while_refresh_is_queued():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id="snapshot-1",
        source_normalized_hash="base-hash",
        generated_by="user-1",
        source_manifest={},
    )
    completed = service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=base["summary_id"],
        summary_sections={"case_overview": "Stored brief."},
        research_results={},
        warnings=[],
        model_metadata={},
    )
    queued, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id="snapshot-2",
        source_normalized_hash="new-hash",
        generated_by="user-1",
        generation_mode="enrichment",
        summary_input_hash="enrichment-hash",
        base_summary_id=completed["summary_id"],
        source_delta_hash="delta-hash",
        source_manifest={},
        refresh_reason="summary_enrichment",
    )
    service.matter_ai_summary_repository.mark_queued(business_id="business-1", summary_id=queued["summary_id"])

    response = service.get_matter_ai_summary_latest(business_id="business-1", matter_id=matter["matter_id"])

    assert response["brief"]["summary_id"] == completed["summary_id"]
    assert response["status"]["run_status"] == "queued"
    assert response["status"]["active_summary_id"] == queued["summary_id"]


def test_latest_matter_intelligence_keeps_completed_brief_when_refresh_fails():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id="snapshot-1",
        source_normalized_hash="base-hash",
        generated_by="user-1",
        source_manifest={},
    )
    completed = service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=base["summary_id"],
        summary_sections={"case_overview": "Stored brief remains usable."},
        research_results={},
        warnings=[],
        model_metadata={},
    )
    failed, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id="snapshot-2",
        source_normalized_hash="new-hash",
        generated_by="user-1",
        generation_mode="enrichment",
        summary_input_hash="enrichment-hash",
        base_summary_id=completed["summary_id"],
        source_delta_hash="delta-hash",
        source_manifest={},
        refresh_reason="summary_enrichment",
    )
    service.matter_ai_summary_repository.mark_failed(
        business_id="business-1",
        summary_id=failed["summary_id"],
        failure_reason="CE response did not include matter_ai_summary_patch",
        model_metadata={"raw_response_status": "invalid_schema"},
    )

    response = service.get_matter_ai_summary_latest(business_id="business-1", matter_id=matter["matter_id"])

    assert response["brief"]["summary_id"] == completed["summary_id"]
    assert response["brief"]["case_overview"] == "Stored brief remains usable."
    assert response["status"]["run_status"] == "completed"
    assert response["status"]["active_run_status"] == "failed"
    assert response["status"]["active_summary_id"] == failed["summary_id"]
    assert response["status"]["failure_reason"] is None
    assert response["status"]["refresh_failure_reason"] == "CE response did not include matter_ai_summary_patch"
    assert response["refresh"]["latest_summary_id"] == completed["summary_id"]


def test_latest_matter_intelligence_keeps_stale_brief_visible_while_court_refresh_is_queued():
    service, *_ = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    base, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id="snapshot-1",
        source_normalized_hash="old-source-hash",
        generated_by="user-1",
        source_manifest={},
    )
    completed = service.matter_ai_summary_repository.mark_completed(
        business_id="business-1",
        summary_id=base["summary_id"],
        summary_sections={
            "case_overview": "Stored brief from the earlier court snapshot.",
            "current_status": "Pending for arguments.",
        },
        research_results={},
        warnings=[],
        model_metadata={},
    )
    service.matter_ai_summary_repository.mark_stale_for_matter(
        business_id="business-1",
        matter_id=matter["matter_id"],
        except_source_hash="new-source-hash",
    )
    queued, _ = service.matter_ai_summary_repository.create_or_get_pending(
        business_id="business-1",
        matter_id=matter["matter_id"],
        source_snapshot_id="snapshot-2",
        source_normalized_hash="new-source-hash",
        generated_by="user-1",
        generation_mode="court_refresh",
        summary_input_hash="new-source-hash",
        source_manifest={},
        refresh_reason="court_snapshot_changed",
    )
    service.matter_ai_summary_repository.mark_queued(business_id="business-1", summary_id=queued["summary_id"])

    response = service.get_matter_ai_summary_latest(business_id="business-1", matter_id=matter["matter_id"])

    assert response["brief"]["summary_id"] == completed["summary_id"]
    assert response["brief"]["case_overview"] == "Stored brief from the earlier court snapshot."
    assert response["status"]["run_status"] == "queued"
    assert response["status"]["active_summary_id"] == queued["summary_id"]
    assert response["brief"]["warnings"][-1]["code"] == "LEGAL_MATTER_SUMMARY_STALE"


def test_latest_matter_intelligence_route_uses_service_layer():
    class FakeLegalMatterService:
        def __init__(self):
            self.calls: list[dict] = []

        def get_matter_ai_summary_latest(self, *, business_id: str, matter_id: str):
            self.calls.append({"business_id": business_id, "matter_id": matter_id})
            return {
                "brief": None,
                "status": {"run_status": "none"},
                "refresh": {"refresh_mode": "no_new_sources", "can_refresh": False},
            }

    app = FastAPI()
    app.include_router(router, prefix="/v1/businesses/me/verticals/legal")
    fake_service = FakeLegalMatterService()
    app.dependency_overrides[get_legal_scope] = lambda: LegalScope(
        user_id="user-1",
        business_id="business-1",
        user={"sub": "user-1", "business_id": "business-1"},
    )
    app.dependency_overrides[get_legal_container] = lambda: SimpleNamespace(service=fake_service)

    try:
        response = TestClient(app).get("/v1/businesses/me/verticals/legal/matters/matter-1/intelligence-brief/latest")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["data"]["status"]["run_status"] == "none"
    assert fake_service.calls == [{"business_id": "business-1", "matter_id": "matter-1"}]


def test_matter_intelligence_refresh_and_status_routes_use_product_route_names():
    class FakeLegalMatterService:
        def __init__(self):
            self.calls: list[dict] = []

        def get_matter_ai_summary_status(self, *, business_id: str, matter_id: str):
            self.calls.append({"method": "status", "business_id": business_id, "matter_id": matter_id})
            return {
                "refresh_status": "no_new_sources",
                "refresh_mode": "no_new_sources",
                "can_refresh": False,
                "new_source_count": 0,
                "new_source_types": [],
                "summary_delta_status": "clean",
                "court_signal_count": 0,
                "new_delta_count": 0,
            }

        def request_matter_ai_summary_enrichment(self, *, business_id: str, matter_id: str, generated_by: str):
            self.calls.append(
                {
                    "method": "refresh",
                    "business_id": business_id,
                    "matter_id": matter_id,
                    "generated_by": generated_by,
                }
            )
            return {
                "refresh_status": "no_new_sources",
                "refresh_mode": "no_new_sources",
                "can_refresh": False,
                "new_source_count": 0,
                "new_source_types": [],
            }

    app = FastAPI()
    app.include_router(router, prefix="/v1/businesses/me/verticals/legal")
    fake_service = FakeLegalMatterService()
    app.dependency_overrides[get_legal_scope] = lambda: LegalScope(
        user_id="user-1",
        business_id="business-1",
        user={"sub": "user-1", "business_id": "business-1"},
    )
    app.dependency_overrides[get_legal_container] = lambda: SimpleNamespace(service=fake_service)

    try:
        client = TestClient(app)
        status_response = client.get(
            "/v1/businesses/me/verticals/legal/matters/matter-1/intelligence-brief/status"
        )
        refresh_response = client.post(
            "/v1/businesses/me/verticals/legal/matters/matter-1/intelligence-brief/refresh"
        )
    finally:
        app.dependency_overrides.clear()

    assert status_response.status_code == 200
    assert refresh_response.status_code == 200
    assert status_response.json()["data"]["refresh_mode"] == "no_new_sources"
    assert refresh_response.json()["data"]["refresh_status"] == "no_new_sources"
    assert fake_service.calls == [
        {"method": "status", "business_id": "business-1", "matter_id": "matter-1"},
        {"method": "status", "business_id": "business-1", "matter_id": "matter-1"},
        {"method": "refresh", "business_id": "business-1", "matter_id": "matter-1", "generated_by": "user-1"},
    ]
