from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v1.internal import learning_observation_routes
from api.v1.internal.dependencies import get_learning_observation_service
from security.internal_service_auth import INTERNAL_SERVICE_KEY_HEADER


class _Settings:
    environment = "production"
    internal_service_api_key = "expected-key"


class _Service:
    def __init__(self):
        self.calls = []

    def record_observations(self, business_id, request):
        self.calls.append((business_id, request))
        return {"stored_count": len(request.candidates), "duplicate_count": 0}


def _client(monkeypatch):
    monkeypatch.setattr(
        "security.internal_service_auth.get_settings",
        lambda: _Settings(),
    )
    service = _Service()
    app = FastAPI()
    app.include_router(learning_observation_routes.router, prefix="/v1")
    app.dependency_overrides[get_learning_observation_service] = lambda: service
    return TestClient(app), service


def test_learning_observation_internal_route_requires_service_key(monkeypatch):
    client, _service = _client(monkeypatch)

    response = client.post(
        "/v1/business/biz-1/learning-observations",
        json={"candidates": []},
    )

    assert response.status_code == 401


def test_learning_observation_internal_route_records_observe_only_candidates(monkeypatch):
    client, service = _client(monkeypatch)

    response = client.post(
        "/v1/business/biz-1/learning-observations",
        headers={INTERNAL_SERVICE_KEY_HEADER: "expected-key"},
        json={
            "request_id": "req-1",
            "session_id": "sess-1",
            "user_id": "user-1",
            "mode": "observe",
            "candidates": [
                {
                    "scope": "user",
                    "type": "work_style",
                    "text": "User prefers source-linked summaries.",
                    "confidence": 0.82,
                    "source_type": "user_explicit",
                    "status": "observed",
                }
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["data"] == {"stored_count": 1, "duplicate_count": 0}
    assert service.calls[0][0] == "biz-1"
    assert service.calls[0][1].candidates[0].status == "observed"
