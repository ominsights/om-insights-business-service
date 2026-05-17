from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v1.auth.dependencies import get_current_user
from api.v1.owner_workspace.dashboard import router


def test_analytics_route_preserves_owner_dashboard_contract():
    """The Angular owner dashboard still calls this route during workspace load."""
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: {
        "sub": "user_1",
        "business_id": "biz_1",
    }

    response = TestClient(app).get(
        "/businesses/me/analytics",
        params={"start_date": "2026-05-01", "end_date": "2026-05-15"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["period"] == {
        "start_date": "2026-05-01",
        "end_date": "2026-05-15",
    }
    assert payload["data"]["summary"]["total_conversations"] == 0
