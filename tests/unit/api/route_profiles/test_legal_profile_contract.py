from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from api.verticals.legal import dependencies as legal_dependencies
from app_bootstrap.factory import create_app


class FakeLegalMatterService:
    def __init__(self):
        self.calls = []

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


def test_legal_profile_executes_matter_list_route_through_service():
    client, service = _client()

    response = client.get("/v1/businesses/me/verticals/legal/matters", params={"page": 2, "page_size": 10})

    assert response.status_code == 200
    assert response.json()["data"]["matters"] == [{"matter_id": "matter_1", "title": "Matter One"}]
    assert ("list_matters", "biz_1", None, None, None, 2, 10) in service.calls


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
