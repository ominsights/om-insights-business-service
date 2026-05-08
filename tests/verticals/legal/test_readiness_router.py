from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.verticals.legal.dependencies import LegalScope, get_legal_container, get_legal_scope
from api.verticals.legal.router import router


class FakeLegalMatterService:
    def __init__(self, packet=None):
        self.packet = packet

    def get_latest_readiness_packet(self, business_id: str, matter_id: str):
        return self.packet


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
