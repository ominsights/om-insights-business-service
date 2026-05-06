"""Account deletion route tests."""

import os

from fastapi.testclient import TestClient

os.environ.setdefault("MONGODB_URI", "mongodb://localhost:27017")
os.environ.setdefault("MONGODB_DATABASE", "test_db")
os.environ.setdefault("ENVIRONMENT", "test")


class FakeAuthService:
    def __init__(self, result):
        self.result = result
        self.deleted_user_id = None

    async def delete_account(self, user_id: str):
        self.deleted_user_id = user_id
        return self.result


def test_delete_current_account_returns_success_envelope():
    from app import app
    from api.v1.auth.dependencies import get_auth_service, get_current_user

    service = FakeAuthService({"success": True, "data": None, "message": "Your account has been deleted"})
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user_123", "business_id": "biz_123"}
    app.dependency_overrides[get_auth_service] = lambda: service

    try:
        response = TestClient(app).delete("/v1/auth/me")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "data": None,
        "message": "Your account has been deleted",
    }
    assert service.deleted_user_id == "user_123"


def test_delete_current_account_not_found_is_sanitized_envelope():
    from app import app
    from api.v1.auth.dependencies import get_auth_service, get_current_user

    service = FakeAuthService(
        {"success": False, "error": {"code": "USER_NOT_FOUND", "message": "User not found"}}
    )
    app.dependency_overrides[get_current_user] = lambda: {"sub": "missing_user"}
    app.dependency_overrides[get_auth_service] = lambda: service

    try:
        response = TestClient(app).delete("/v1/auth/me")
    finally:
        app.dependency_overrides.clear()

    body = response.json()
    assert response.status_code == 404
    assert body["success"] is False
    assert body["data"] is None
    assert body["message"] == "User not found"
    assert body["error"]["code"] == "USER_NOT_FOUND"
