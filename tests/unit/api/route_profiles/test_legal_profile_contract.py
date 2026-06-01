from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from api.verticals.legal import dependencies as legal_dependencies
from api.verticals.legal.routes import import_routes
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


class FakeLegalMatterService:
    def __init__(self):
        self.calls = []
        self.import_requires_capacity = True
        self.confirm_status = "active"
        self.confirm_created_new_matter = True
        self.import_capacity_error = None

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
