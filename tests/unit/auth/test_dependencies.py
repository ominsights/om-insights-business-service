import pytest
from fastapi import HTTPException

from api.v1.auth.dependencies import get_current_admin, get_current_user


class _Request:
    def __init__(self, scope: dict):
        self.scope = scope


class _AuthService:
    def __init__(self, payload):
        self.payload = payload

    def validate_access_token(self, _token: str):
        return self.payload

    def refresh_principal_claims(self, claims: dict):
        return claims


@pytest.mark.asyncio
async def test_get_current_user_prefers_lambda_gateway_jwt_claims(monkeypatch):
    monkeypatch.setattr(
        "api.v1.auth.dependencies.get_auth_service",
        lambda: _AuthService({"sub": "unused"}),
    )
    request = _Request(
        {
            "aws.event": {
                "requestContext": {
                    "authorizer": {
                        "jwt": {"claims": {"sub": "jwt-user", "role": "admin"}},
                    },
                },
            },
        }
    )

    result = await get_current_user(request=request)

    assert result == {"sub": "jwt-user", "role": "admin"}


@pytest.mark.asyncio
async def test_get_current_user_prefers_lambda_authorizer_claims(monkeypatch):
    monkeypatch.setattr(
        "api.v1.auth.dependencies.get_auth_service",
        lambda: _AuthService({"sub": "unused"}),
    )
    request = _Request(
        {
            "aws.event": {
                "requestContext": {
                    "authorizer": {
                        "sub": "authorizer-user",
                        "role": "super_admin",
                    },
                },
            },
        }
    )

    result = await get_current_user(request=request)

    assert result == {"sub": "authorizer-user", "role": "super_admin"}


@pytest.mark.asyncio
async def test_get_current_user_rejects_missing_authorization_header():
    with pytest.raises(HTTPException) as exc:
        await get_current_user(authorization=None, request=_Request({}))

    assert exc.value.status_code == 401
    assert exc.value.detail["code"] == "MISSING_TOKEN"


@pytest.mark.asyncio
async def test_get_current_user_rejects_invalid_auth_header_format():
    with pytest.raises(HTTPException) as exc:
        await get_current_user(authorization="BadFormat", request=_Request({}))

    assert exc.value.status_code == 401
    assert exc.value.detail["code"] == "INVALID_TOKEN_FORMAT"


@pytest.mark.asyncio
async def test_get_current_user_rejects_invalid_bearer_token(monkeypatch):
    monkeypatch.setattr("api.v1.auth.dependencies.get_auth_service", lambda: _AuthService(None))

    with pytest.raises(HTTPException) as exc:
        await get_current_user(authorization="Bearer not-valid", request=_Request({}))

    assert exc.value.status_code == 401
    assert exc.value.detail["code"] == "INVALID_TOKEN"


@pytest.mark.asyncio
async def test_get_current_user_accepts_valid_bearer_token(monkeypatch):
    monkeypatch.setattr(
        "api.v1.auth.dependencies.get_auth_service",
        lambda: _AuthService({"sub": "from-local-jwt", "role": "owner"}),
    )

    result = await get_current_user(authorization="Bearer valid-token", request=_Request({}))

    assert result == {"sub": "from-local-jwt", "role": "owner"}


@pytest.mark.asyncio
async def test_get_current_admin_allows_admin_roles():
    current_user = {"sub": "user-1", "role": "admin"}

    assert await get_current_admin(current_user) == current_user


@pytest.mark.asyncio
async def test_get_current_admin_allows_super_admin_roles():
    current_user = {"sub": "user-1", "role": "super_admin"}

    assert await get_current_admin(current_user) == current_user


@pytest.mark.asyncio
async def test_get_current_admin_rejects_non_admin_user():
    with pytest.raises(HTTPException) as exc:
        await get_current_admin({"sub": "user-1", "role": "owner"})

    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == "NOT_ADMIN"
