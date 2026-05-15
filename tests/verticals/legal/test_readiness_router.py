from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.verticals.legal.dependencies import (
    LegalScope,
    get_legal_container,
    get_legal_scope,
)
from api.verticals.legal.router import router


class FakeLegalMatterService:
    def __init__(self, packet=None):
        self.packet = packet
        self.feedback_calls = []

    def get_latest_readiness_packet(self, business_id: str, matter_id: str):
        return self.packet

    def submit_readiness_packet_feedback(
        self,
        business_id: str,
        matter_id: str,
        packet_id: str,
        payload,
        *,
        feedback_by: str,
    ):
        self.feedback_calls.append(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "packet_id": packet_id,
                "missed_important": payload.missed_important,
                "feedback_text": payload.feedback_text,
                "feedback_by": feedback_by,
            }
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


def test_latest_readiness_returns_empty_state_when_no_packet_exists():
    app = FastAPI()
    app.include_router(router, prefix="/v1/businesses/me/verticals/legal")
    app.dependency_overrides[get_legal_scope] = lambda: LegalScope(
        user_id="user-1",
        business_id="business-1",
        user={"sub": "user-1", "business_id": "business-1"},
    )
    app.dependency_overrides[get_legal_container] = lambda: SimpleNamespace(
        service=FakeLegalMatterService(packet=None)
    )

    try:
        response = TestClient(app).get(
            "/v1/businesses/me/verticals/legal/matters/matter-1/readiness/latest"
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {"success": True, "data": {"packet": None}}


def test_readiness_feedback_route_uses_service_layer():
    app = FastAPI()
    app.include_router(router, prefix="/v1/businesses/me/verticals/legal")
    fake_service = FakeLegalMatterService()
    app.dependency_overrides[get_legal_scope] = lambda: LegalScope(
        user_id="user-1",
        business_id="business-1",
        user={"sub": "user-1", "business_id": "business-1"},
    )
    app.dependency_overrides[get_legal_container] = lambda: SimpleNamespace(
        service=fake_service
    )

    try:
        response = TestClient(app).patch(
            "/v1/businesses/me/verticals/legal/matters/matter-1/readiness/packet-1/feedback",
            json={"missed_important": True, "feedback_text": "Add the costs order."},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["data"]["packet"]["missed_important_feedback"] == {
        "missed_important": True,
        "response": "Add the costs order.",
        "captured_by": "user-1",
    }
    assert fake_service.feedback_calls == [
        {
            "business_id": "business-1",
            "matter_id": "matter-1",
            "packet_id": "packet-1",
            "missed_important": True,
            "feedback_text": "Add the costs order.",
            "feedback_by": "user-1",
        }
    ]
