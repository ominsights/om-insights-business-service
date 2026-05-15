from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v1.auth.dependencies import get_current_admin
from api.v1.platform_admin.dependencies import (
    get_platform_admin_business_service,
    get_platform_admin_user_service,
)
from api.v1.platform_admin.router import router
from app import app as full_app


class FakePlatformAdminBusinessService:
    def list_businesses(self, **_kwargs):
        return {"items": [], "total": 0, "page": 1, "page_size": 20, "total_pages": 0}

    def get_statistics(self):
        return {
            "total_businesses": 0,
            "by_status": {},
            "by_domain": {},
            "recent_registrations": {},
        }

    def get_business(self, business_id):
        return {"business_id": business_id, "business_name": "Demo Legal"}

    def update_business(self, business_id, request):
        return {"business_id": business_id, "business_name": request.business_name}

    def change_status(self, business_id, request):
        return {"business_id": business_id, "new_status": request.new_status.value}

    def bulk_change_status(self, **_kwargs):
        return {"success": ["biz_1"], "failed": []}

    def delete_business(self, business_id):
        return business_id == "biz_1"

    def get_tools(self, business_id):
        return {"business_id": business_id, "available_tools": [], "total_enabled": 0}

    def update_tools(self, business_id, request):
        return {"business_id": business_id, "disabled_tools": request.disable_tools}

    def lookup_by_phone(self, phone_number):
        if phone_number == "+919999999999":
            return {
                "found": True,
                "business_id": "biz_1",
                "business_name": "Demo Legal",
                "status": "active",
            }
        return None


class FakePlatformAdminUserService:
    def list_users(self, **_kwargs):
        return {
            "users": [],
            "pagination": {"page": 1, "limit": 20, "total": 0, "total_pages": 0},
        }

    def suspend_user(self, user_id):
        return user_id == "user_1"


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_admin] = lambda: {
        "sub": "admin_1",
        "role": "admin",
    }
    app.dependency_overrides[get_platform_admin_business_service] = (
        lambda: FakePlatformAdminBusinessService()
    )
    app.dependency_overrides[get_platform_admin_user_service] = (
        lambda: FakePlatformAdminUserService()
    )
    return TestClient(app)


def test_platform_admin_ui_compat_routes_are_mounted_in_full_app():
    paths = {getattr(route, "path", "") for route in full_app.routes}

    assert "/v1/admin/businesses/{business_id}" in paths
    assert "/v1/admin/businesses/{business_id}/tools" in paths


def test_platform_admin_business_detail_route_uses_service_boundary():
    response = _client().get("/admin/businesses/biz_1")

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "data": {"business_id": "biz_1", "business_name": "Demo Legal"},
    }


def test_platform_admin_business_tools_route_uses_service_boundary():
    response = _client().get("/admin/businesses/biz_1/tools")

    assert response.status_code == 200
    assert response.json()["data"]["business_id"] == "biz_1"


def test_platform_admin_user_suspend_route_uses_service_boundary():
    response = _client().post("/admin/users/user_1/suspend")

    assert response.status_code == 200
    assert response.json()["success"] is True
