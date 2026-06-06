from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from api.verticals.legal import dependencies as legal_dependencies
from api.verticals.legal.routes import (
    import_routes,
    matter_routes,
    obligation_routes,
    readiness_routes,
    timeline_routes,
)
from app_bootstrap.factory import create_app
from services.verticals.legal.errors import LegalProviderError


class FakeConfirmImportResult:
    def __init__(self, *, snapshot_id: str, status: str, created_new_matter: bool):
        self.matter = SimpleNamespace(status=status)
        self.created_new_matter = created_new_matter
        self.snapshot_id = snapshot_id

    def model_dump(self, mode: str = "json"):
        return {
            "matter_id": "matter_imported",
            "snapshot_id": self.snapshot_id,
            "created_new_matter": self.created_new_matter,
            "matter": {"matter_id": "matter_imported", "status": self.matter.status},
            "timeline_count": 0,
            "obligation_count": 0,
            "change_signal_count": 0,
        }


class FakeImportRefreshResult:
    def __init__(self, *, status: str):
        self.status = status

    def model_dump(self, mode: str = "json"):
        return {
            "status": self.status,
            "cnr_number": "DLHC010001232026",
            "provider": "ecourts_india",
            "message": "Checking that the latest court record has settled before saving.",
            "checked_at": "2026-06-06T00:00:00Z",
            "retry_after_seconds": 10,
            "max_wait_seconds": 600,
            "refresh_snapshot_id": "refresh-snapshot-1",
            "candidate": None,
            "warnings": [],
        }


class FakeLegalMatterService:
    def __init__(self):
        self.calls = []
        self.import_requires_capacity = True
        self.confirm_status = "active"
        self.confirm_created_new_matter = True
        self.import_preview_status = "observed_case_detail"
        self.import_capacity_error = None
        self.obligation_review_rate_key = "legal_matter_obligation_review:matter_1:source-scope"
        self.obligation_review_run_id = "obligation-review-run-1"
        self.obligation_review_status = "queued"
        self.refresh_status_payload = {
            "refresh_status": "brief_update_available",
            "latest_summary_id": "summary-old",
            "summary_id": None,
            "base_summary_id": "summary-old",
            "source_delta_count": 1,
            "source_change_types": ["uploaded_document"],
            "can_refresh": True,
            "refresh_mode": "delta_aware_refresh",
            "generation_mode": None,
            "research_policy": None,
            "brief_source_status": "brief_update_available",
            "source_delta_summary": {"changed": 1},
            "brief_change_summary": None,
            "court_signal_count": 0,
            "highest_signal_severity": None,
            "brief_update_source_count": 1,
            "brief_update_score": 7,
            "brief_update_reason_codes": ["order_document_changed"],
        }
        self.refresh_result = {
            "refresh_status": "pending",
            "refresh_mode": "delta_aware_refresh",
            "summary_id": "summary-pending",
            "research_policy": "bounded_research",
            "source_delta_count": 1,
            "source_change_types": ["uploaded_document"],
            "can_refresh": True,
        }

    def list_matters(self, business_id, *, status=None, query_text=None, date_filter=None, page=1, page_size=25):
        self.calls.append(
            (
                "list_matters",
                business_id,
                status,
                query_text,
                date_filter,
                page,
                page_size,
            )
        )
        return [{"matter_id": "matter_1", "title": "Matter One"}], 1

    def import_confirm_requires_active_matter_capacity(self, business_id, snapshot_id):
        self.calls.append(("import_confirm_requires_active_matter_capacity", business_id, snapshot_id))
        if self.import_capacity_error:
            raise self.import_capacity_error
        return self.import_requires_capacity

    async def preview_import_from_cnr(self, business_id, payload):
        self.calls.append(("preview_import_from_cnr", business_id, payload.cnr_number))
        return FakeImportRefreshResult(status=self.import_preview_status)

    async def check_cnr_import_refresh(self, business_id, refresh_snapshot_id):
        self.calls.append(("check_cnr_import_refresh", business_id, refresh_snapshot_id))
        return FakeImportRefreshResult(status=self.import_preview_status)

    def confirm_import_from_snapshot(self, business_id, payload, *, generated_by=None):
        self.calls.append(
            (
                "confirm_import_from_snapshot",
                business_id,
                payload.snapshot_id,
                payload.representation.represented_side,
                tuple(payload.representation.selected_party_refs),
                hasattr(payload, "matter"),
                generated_by,
            )
        )
        return FakeConfirmImportResult(
            snapshot_id=payload.snapshot_id,
            status=self.confirm_status,
            created_new_matter=self.confirm_created_new_matter,
        )

    def get_latest_readiness_packet(self, business_id, matter_id):
        self.calls.append(("get_latest_readiness_packet", business_id, matter_id))
        return None

    def link_documents(self, business_id, matter_id, payload):
        normalized_links = payload.normalized_links()
        self.calls.append(
            (
                "link_documents",
                business_id,
                matter_id,
                tuple(
                    (link.document_id, str(getattr(link.role, "value", link.role))) for link in normalized_links
                ),
            )
        )
        return {"matter_id": matter_id, "linked_document_ids": [link.document_id for link in normalized_links]}

    def link_timeline_document(self, business_id, matter_id, event_id, payload):
        self.calls.append(
            (
                "link_timeline_document",
                business_id,
                matter_id,
                event_id,
                payload.document_id,
                str(getattr(payload.role, "value", payload.role)),
            )
        )
        return {"event_id": event_id, "linked_document_id": payload.document_id}

    def augment_readiness_packet(self, business_id, matter_id, payload, *, generated_by, plan_code):
        self.calls.append(
            (
                "augment_readiness_packet",
                business_id,
                matter_id,
                payload.base_packet_id,
                generated_by,
                plan_code,
            )
        )
        return {"packet_id": "packet-augmented-1", "matter_id": matter_id, "base_packet_id": payload.base_packet_id}

    def submit_readiness_packet_feedback(
        self,
        business_id,
        matter_id,
        packet_id,
        payload,
        *,
        feedback_by,
    ):
        self.calls.append(
            (
                "submit_readiness_packet_feedback",
                business_id,
                matter_id,
                packet_id,
                payload.missed_important,
                payload.feedback_text,
                feedback_by,
            )
        )
        return {
            "packet_id": packet_id,
            "matter_id": matter_id,
            "missed_important_feedback": {
                "missed_important": payload.missed_important,
                "response": payload.feedback_text,
                "captured_by": feedback_by,
            },
        }

    def obligation_review_rate_idempotency_key(self, business_id, matter_id, payload):
        self.calls.append(
            (
                "obligation_review_rate_idempotency_key",
                business_id,
                matter_id,
                payload.idempotency_key,
                payload.force_rerun,
            )
        )
        return self.obligation_review_rate_key

    def request_obligation_review_run(self, business_id, matter_id, payload, *, requested_by, plan_code):
        self.calls.append(
            (
                "request_obligation_review_run",
                business_id,
                matter_id,
                payload.idempotency_key,
                payload.force_rerun,
                requested_by,
                plan_code,
            )
        )
        return SimpleNamespace(
            run_id=self.obligation_review_run_id,
            status=self.obligation_review_status,
            model_dump=lambda mode="json": {
                "run_id": self.obligation_review_run_id,
                "status": self.obligation_review_status,
                "workflow_kind": "legal_matter_obligation_review",
            },
        )

    def get_obligation_review_status(self, *, business_id, matter_id):
        self.calls.append(("get_obligation_review_status", business_id, matter_id))
        return SimpleNamespace(
            run_id=self.obligation_review_run_id,
            status=self.obligation_review_status,
            model_dump=lambda mode="json": {
                "run_id": self.obligation_review_run_id,
                "status": self.obligation_review_status,
                "workflow_kind": "legal_matter_obligation_review",
            },
        )

    def get_matter_ai_summary_status(self, *, business_id, matter_id):
        self.calls.append(("get_matter_ai_summary_status", business_id, matter_id))
        return dict(self.refresh_status_payload)

    def request_matter_intelligence_brief_refresh(
        self,
        *,
        business_id,
        matter_id,
        generated_by,
    ):
        self.calls.append(
            (
                "request_matter_intelligence_brief_refresh",
                business_id,
                matter_id,
                generated_by,
            )
        )
        return dict(self.refresh_result)


def _client():
    app = create_app(route_profile="legal")
    service = FakeLegalMatterService()
    app.dependency_overrides[legal_dependencies.get_legal_scope] = lambda: legal_dependencies.LegalScope(
        user_id="user_1",
        business_id="biz_1",
        user={"sub": "user_1", "business_id": "biz_1", "role": "owner"},
    )
    app.dependency_overrides[legal_dependencies.get_legal_container] = lambda: SimpleNamespace(service=service)
    return TestClient(app), service


def _confirm_payload():
    return {
        "snapshot_id": "snapshot-1",
        "representation": {
            "represented_side": "petitioner",
            "selected_party_refs": ["petitioner:0"],
            "selection_mode": "single",
        },
    }


def test_legal_profile_executes_matter_list_route_through_service():
    client, service = _client()

    response = client.get("/v1/businesses/me/verticals/legal/matters", params={"page": 2, "page_size": 10})

    assert response.status_code == 200
    assert response.json()["data"]["matters"] == [{"matter_id": "matter_1", "title": "Matter One"}]
    assert ("list_matters", "biz_1", None, None, None, 2, 10) in service.calls


def test_legal_profile_import_preview_observed_case_detail_returns_accepted():
    client, service = _client()

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/import-cnr/preview",
        json={"cnr_number": "DLHC010001232026"},
    )

    assert response.status_code == 202
    assert response.json()["data"]["status"] == "observed_case_detail"
    assert service.calls == [("preview_import_from_cnr", "biz_1", "DLHC010001232026")]


def test_legal_profile_import_preview_check_observed_case_detail_returns_accepted():
    client, service = _client()

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/import-cnr/preview/refresh-snapshot-1",
        json={},
    )

    assert response.status_code == 202
    assert response.json()["data"]["status"] == "observed_case_detail"
    assert service.calls == [("check_cnr_import_refresh", "biz_1", "refresh-snapshot-1")]


def test_legal_profile_confirm_import_route_uses_snapshot_contract_not_browser_matter(monkeypatch):
    client, service = _client()
    entitlement_calls = []
    usage_calls = []
    monkeypatch.setattr(
        import_routes,
        "check_entitlement",
        lambda **kwargs: entitlement_calls.append(kwargs) or SimpleNamespace(current_plan="free"),
    )
    monkeypatch.setattr(
        import_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/import-cnr/confirm",
        json=_confirm_payload(),
    )

    assert response.status_code == 201
    assert response.json()["data"]["created_new_matter"] is True
    assert (
        "import_confirm_requires_active_matter_capacity",
        "biz_1",
        "snapshot-1",
    ) in service.calls
    assert (
        "confirm_import_from_snapshot",
        "biz_1",
        "snapshot-1",
        "petitioner",
        ("petitioner:0",),
        False,
        "user_1",
    ) in service.calls
    assert len(entitlement_calls) == 1
    assert len(usage_calls) == 1
    assert entitlement_calls[0]["metadata"] == {
        "operation": "legal_cnr_import_confirm",
        "snapshot_id": "snapshot-1",
        "idempotency_key": "legal_cnr_import_confirm:snapshot-1",
    }
    assert usage_calls[0]["metadata"] == {
        "operation": "legal_cnr_import_confirm",
        "snapshot_id": "snapshot-1",
        "idempotency_key": "legal_cnr_import_confirm:snapshot-1",
    }


def test_legal_profile_confirm_import_accepts_large_all_on_side_selection(monkeypatch):
    client, service = _client()
    monkeypatch.setattr(
        import_routes,
        "check_entitlement",
        lambda **kwargs: SimpleNamespace(current_plan="free"),
    )
    monkeypatch.setattr(import_routes, "record_entitled_usage", lambda **kwargs: None)
    selected_refs = [f"respondent:{index}" for index in range(30)]

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/import-cnr/confirm",
        json={
            "snapshot_id": "snapshot-large-side",
            "representation": {
                "represented_side": "respondent",
                "selected_party_refs": selected_refs,
                "selection_mode": "all_on_side",
            },
        },
    )

    assert response.status_code == 201
    assert (
        "confirm_import_from_snapshot",
        "biz_1",
        "snapshot-large-side",
        "respondent",
        tuple(selected_refs),
        False,
        "user_1",
    ) in service.calls


def test_legal_profile_confirm_import_replay_does_not_record_create_usage(monkeypatch):
    client, service = _client()
    service.import_requires_capacity = False
    service.confirm_created_new_matter = False
    entitlement_calls = []
    usage_calls = []
    monkeypatch.setattr(
        import_routes,
        "check_entitlement",
        lambda **kwargs: entitlement_calls.append(kwargs) or SimpleNamespace(current_plan="free"),
    )
    monkeypatch.setattr(
        import_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/import-cnr/confirm",
        json=_confirm_payload(),
    )

    assert response.status_code == 201
    assert response.json()["data"]["created_new_matter"] is False
    assert entitlement_calls == []
    assert usage_calls == []


def test_legal_profile_confirm_import_rejects_removed_browser_matter_override():
    client, service = _client()

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/import-cnr/confirm",
        json={
            "snapshot_id": "snapshot-1",
            "representation": {
                "represented_side": "petitioner",
                "selected_party_refs": ["petitioner:0"],
                "selection_mode": "single",
            },
            "matter": {"status": "active"},
        },
    )

    assert response.status_code == 422
    assert not any(call[0] == "confirm_import_from_snapshot" for call in service.calls)


def test_legal_profile_confirm_import_rejects_legacy_role_only_payload():
    client, service = _client()

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/import-cnr/confirm",
        json={"snapshot_id": "snapshot-1", "client_role": "petitioner"},
    )

    assert response.status_code == 422
    assert not any(call[0] == "confirm_import_from_snapshot" for call in service.calls)


def test_legal_profile_confirm_import_translates_snapshot_errors_before_entitlement(monkeypatch):
    client, service = _client()
    service.import_capacity_error = LegalProviderError(
        code="LEGAL_IMPORT_SNAPSHOT_NOT_FOUND",
        message="The import preview was not found or has expired",
        provider="ecourts_india",
        status_code=404,
    )
    entitlement_calls = []
    monkeypatch.setattr(
        import_routes,
        "check_entitlement",
        lambda **kwargs: entitlement_calls.append(kwargs) or SimpleNamespace(current_plan="free"),
    )

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/import-cnr/confirm",
        json={
            **_confirm_payload(),
            "snapshot_id": "missing-snapshot",
        },
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "LEGAL_IMPORT_SNAPSHOT_NOT_FOUND"
    assert entitlement_calls == []
    assert not any(call[0] == "confirm_import_from_snapshot" for call in service.calls)


def test_legal_profile_obligation_review_billing_is_idempotent_by_source_packet_and_run(monkeypatch):
    client, service = _client()
    entitlement_calls = []
    usage_calls = []
    monkeypatch.setattr(
        obligation_routes,
        "check_entitlement",
        lambda **kwargs: entitlement_calls.append(kwargs) or SimpleNamespace(current_plan="growth"),
    )
    monkeypatch.setattr(
        obligation_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/matter_1/obligations/review",
        json={},
    )

    assert response.status_code == 200
    assert response.json()["data"]["obligation_review_run"]["run_id"] == "obligation-review-run-1"
    assert (
        "obligation_review_rate_idempotency_key",
        "biz_1",
        "matter_1",
        None,
        False,
    ) in service.calls
    assert (
        "request_obligation_review_run",
        "biz_1",
        "matter_1",
        None,
        False,
        "user_1",
        "growth",
    ) in service.calls
    assert entitlement_calls[0]["metadata"]["idempotency_key"] == service.obligation_review_rate_key
    assert entitlement_calls[0]["metadata"]["operation"] == "legal_matter_obligation_review"
    assert usage_calls[0]["metadata"]["idempotency_key"] == (
        "legal_matter_obligation_review_run:obligation-review-run-1"
    )
    assert usage_calls[0]["metadata"]["run_id"] == "obligation-review-run-1"
    assert usage_calls[0]["metadata"]["status"] == "queued"


def test_legal_profile_obligation_review_immediate_failed_run_does_not_record_usage(monkeypatch):
    client, service = _client()
    service.obligation_review_status = "failed"
    entitlement_calls = []
    usage_calls = []
    monkeypatch.setattr(
        obligation_routes,
        "check_entitlement",
        lambda **kwargs: entitlement_calls.append(kwargs) or SimpleNamespace(current_plan="growth"),
    )
    monkeypatch.setattr(
        obligation_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/matter_1/obligations/review",
        json={},
    )

    assert response.status_code == 200
    assert response.json()["data"]["obligation_review_run"]["status"] == "failed"
    assert entitlement_calls
    assert usage_calls == []


def test_legal_profile_obligation_review_preflight_errors_do_not_charge(monkeypatch):
    client, service = _client()
    entitlement_calls = []
    usage_calls = []
    service.obligation_review_rate_key = None

    def _raise_scope_error(*args, **kwargs):
        raise LegalProviderError(
            code="LEGAL_OBLIGATION_REVIEW_SOURCE_PACKET_UNAVAILABLE",
            message="Matter sources are not available for review",
            provider="legal",
            status_code=400,
        )

    service.obligation_review_rate_idempotency_key = _raise_scope_error
    monkeypatch.setattr(
        obligation_routes,
        "check_entitlement",
        lambda **kwargs: entitlement_calls.append(kwargs) or SimpleNamespace(current_plan="growth"),
    )
    monkeypatch.setattr(
        obligation_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/matter_1/obligations/review",
        json={},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "LEGAL_OBLIGATION_REVIEW_SOURCE_PACKET_UNAVAILABLE"
    assert entitlement_calls == []
    assert usage_calls == []
    assert not any(call[0] == "request_obligation_review_run" for call in service.calls)


def test_legal_profile_obligation_review_status_uses_product_run_contract():
    client, service = _client()

    response = client.get(
        "/v1/businesses/me/verticals/legal/matters/matter_1/obligations/review-status",
    )

    assert response.status_code == 200
    assert response.json()["data"]["obligation_review_run"]["workflow_kind"] == "legal_matter_obligation_review"
    assert ("get_obligation_review_status", "biz_1", "matter_1") in service.calls


def test_legal_profile_brief_refresh_rate_check_is_idempotent_for_same_visible_state(monkeypatch):
    client, service = _client()
    entitlement_calls = []
    usage_calls = []
    monkeypatch.setattr(
        matter_routes,
        "check_entitlement",
        lambda **kwargs: entitlement_calls.append(kwargs) or SimpleNamespace(current_plan="growth"),
    )
    monkeypatch.setattr(
        matter_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/matter_1/intelligence-brief/refresh",
        json={},
    )

    assert response.status_code == 200
    assert response.json()["data"]["refresh_status"] == "pending"
    assert len(entitlement_calls) == 1
    metadata = entitlement_calls[0]["metadata"]
    assert metadata["operation"] == "legal_case_intelligence_brief_refresh"
    assert metadata["matter_id"] == "matter_1"
    assert metadata["idempotency_key"].startswith("legal_case_intelligence_brief_refresh:")
    assert usage_calls == []
    assert (
        "request_matter_intelligence_brief_refresh",
        "biz_1",
        "matter_1",
        "user_1",
    ) in service.calls


def test_legal_profile_brief_refresh_accepts_empty_body(monkeypatch):
    client, service = _client()
    entitlement_calls = []
    monkeypatch.setattr(
        matter_routes,
        "check_entitlement",
        lambda **kwargs: entitlement_calls.append(kwargs) or SimpleNamespace(current_plan="growth"),
    )

    response = client.post("/v1/businesses/me/verticals/legal/matters/matter_1/intelligence-brief/refresh")

    assert response.status_code == 200
    assert response.json()["data"]["refresh_status"] == "pending"
    assert len(entitlement_calls) == 1
    assert (
        "request_matter_intelligence_brief_refresh",
        "biz_1",
        "matter_1",
        "user_1",
    ) in service.calls


def test_legal_profile_brief_refresh_records_usage_by_created_summary_id(monkeypatch):
    client, service = _client()
    service.refresh_result = {
        **service.refresh_result,
        "refresh_status": "queued",
        "summary_id": "summary-new",
        "research_policy": "bounded_research",
    }
    entitlement_calls = []
    usage_calls = []
    monkeypatch.setattr(
        matter_routes,
        "check_entitlement",
        lambda **kwargs: entitlement_calls.append(kwargs) or SimpleNamespace(current_plan="growth"),
    )
    monkeypatch.setattr(
        matter_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/matter_1/intelligence-brief/refresh",
        json={},
    )

    assert response.status_code == 200
    assert response.json()["data"]["refresh_status"] == "queued"
    assert entitlement_calls[0]["metadata"]["idempotency_key"].startswith(
        "legal_case_intelligence_brief_refresh:"
    )
    assert usage_calls[0]["metadata"]["idempotency_key"] == "legal_case_intelligence_brief_refresh_run:summary-new"
    assert usage_calls[0]["metadata"]["summary_id"] == "summary-new"
    assert usage_calls[0]["metadata"]["research_policy"] == "bounded_research"


def test_legal_profile_brief_refresh_rejects_legacy_include_research_payload():
    client, _service = _client()

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/matter_1/intelligence-brief/refresh",
        json={"include_research": True},
    )

    assert response.status_code == 422


def test_legal_profile_link_matter_documents_billing_uses_request_idempotency(monkeypatch):
    client, service = _client()
    entitlement_calls = []
    usage_calls = []
    monkeypatch.setattr(
        matter_routes,
        "check_entitlement",
        lambda **kwargs: entitlement_calls.append(kwargs) or SimpleNamespace(current_plan="growth"),
    )
    monkeypatch.setattr(
        matter_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/matter_1/documents/link",
        json={"linked_documents": [{"document_id": "doc_1", "role": "order"}]},
    )

    assert response.status_code == 200
    assert response.json()["data"]["matter"]["linked_document_ids"] == ["doc_1"]
    metadata = entitlement_calls[0]["metadata"]
    assert metadata["operation"] == "legal_matter_document_link"
    assert metadata["matter_id"] == "matter_1"
    assert metadata["idempotency_key"].startswith("legal_matter_document_link:")
    assert usage_calls[0]["metadata"] == metadata
    assert (
        "link_documents",
        "biz_1",
        "matter_1",
        (("doc_1", "order"),),
    ) in service.calls


def test_legal_profile_link_timeline_document_billing_uses_request_idempotency(monkeypatch):
    client, service = _client()
    entitlement_calls = []
    usage_calls = []
    monkeypatch.setattr(
        timeline_routes,
        "check_entitlement",
        lambda **kwargs: entitlement_calls.append(kwargs) or SimpleNamespace(current_plan="growth"),
    )
    monkeypatch.setattr(
        timeline_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/matter_1/timeline/event_1/document",
        json={"document_id": "doc_1", "role": "order"},
    )

    assert response.status_code == 200
    metadata = entitlement_calls[0]["metadata"]
    assert metadata["operation"] == "legal_timeline_document_link"
    assert metadata["matter_id"] == "matter_1"
    assert metadata["event_id"] == "event_1"
    assert metadata["document_id"] == "doc_1"
    assert metadata["idempotency_key"].startswith("legal_timeline_document_link:")
    assert usage_calls[0]["metadata"] == metadata
    assert (
        "link_timeline_document",
        "biz_1",
        "matter_1",
        "event_1",
        "doc_1",
        "order",
    ) in service.calls


def test_legal_profile_readiness_augment_records_usage_after_success(monkeypatch):
    client, service = _client()
    entitlement_calls = []
    usage_calls = []
    monkeypatch.setattr(
        readiness_routes,
        "check_entitlement",
        lambda **kwargs: entitlement_calls.append(kwargs) or SimpleNamespace(current_plan="growth"),
    )
    monkeypatch.setattr(
        readiness_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )

    response = client.post(
        "/v1/businesses/me/verticals/legal/matters/matter_1/readiness/augment",
        json={"base_packet_id": "packet-base-1"},
    )

    assert response.status_code == 200
    assert response.json()["data"]["packet"]["packet_id"] == "packet-augmented-1"
    assert len(entitlement_calls) == 1
    assert usage_calls[0]["metadata"] == {
        "operation": "legal_readiness_packet_augment",
        "matter_id": "matter_1",
        "base_packet_id": "packet-base-1",
        "packet_id": "packet-augmented-1",
        "idempotency_key": "legal_readiness_packet_augment:packet-augmented-1",
    }
    assert (
        "augment_readiness_packet",
        "biz_1",
        "matter_1",
        "packet-base-1",
        "user_1",
        "growth",
    ) in service.calls


def test_legal_profile_keeps_readiness_latest_empty_packet_shape():
    client, service = _client()

    response = client.get("/v1/businesses/me/verticals/legal/matters/matter_1/readiness/latest")

    assert response.status_code == 200
    assert response.json() == {"success": True, "data": {"packet": None}}
    assert ("get_latest_readiness_packet", "biz_1", "matter_1") in service.calls


def test_legal_profile_feedback_route_reaches_service_with_scope():
    client, service = _client()

    response = client.patch(
        "/v1/businesses/me/verticals/legal/matters/matter_1/readiness/packet_1/feedback",
        json={"missed_important": True, "feedback_text": "Add the costs order."},
    )

    assert response.status_code == 200
    assert response.json()["data"]["packet"]["missed_important_feedback"] == {
        "missed_important": True,
        "response": "Add the costs order.",
        "captured_by": "user_1",
    }
    assert (
        "submit_readiness_packet_feedback",
        "biz_1",
        "matter_1",
        "packet_1",
        True,
        "Add the costs order.",
        "user_1",
    ) in service.calls


def test_legal_profile_excludes_core_and_query_routes():
    client, _ = _client()

    assert client.get("/v1/auth/me").status_code == 404
    assert client.post("/v1/query", json={"query": "hello"}).status_code == 404
