"""Auth login contract tests."""

import bcrypt
import pytest

from config.settings import Settings
from models.identity.auth import LoginRequest
from models.identity.entities import User, UserRole, UserStatus
from services.identity.auth_service import AuthService


class FakeUserRepository:
    def __init__(self, user):
        self.user = user
        self.last_login_user_id = None

    def get_by_email(self, email: str):
        if self.user and self.user.email == email.lower():
            return self.user
        return None

    def update_last_login(self, user_id: str):
        self.last_login_user_id = user_id


class FakeSessionRepository:
    def __init__(self):
        self.created = []

    def create(self, session):
        self.created.append(session)
        return session


class FakeOTPRepository:
    pass


class FakeEmailAdapter:
    pass


class FakeBusinessRepository:
    pass


@pytest.mark.asyncio
async def test_login_accepts_legacy_user_document_without_is_active_field():
    password = "CorrectHorse1"
    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    user = User.from_mongo_dict(
        {
            "_id": "user_legacy",
            "email": "legacy@example.com",
            "phone": "+15555555555",
            "password_hash": password_hash,
            "name": "Legacy User",
            "role": UserRole.BUSINESS_OWNER.value,
            "business_id": "biz_legacy",
            "status": UserStatus.VERIFIED.value,
            "is_verified": True,
        }
    )
    user_repo = FakeUserRepository(user)
    session_repo = FakeSessionRepository()
    service = AuthService(
        user_repo=user_repo,
        session_repo=session_repo,
        otp_repo=FakeOTPRepository(),
        email_adapter=FakeEmailAdapter(),
        settings=Settings(environment="test", jwt_secret_key="test-secret"),
        business_repo=FakeBusinessRepository(),
    )

    result = await service.login(LoginRequest(email="legacy@example.com", password=password))

    assert user.is_active is True
    assert result["success"] is True
    assert result["data"]["user"]["user_id"] == "user_legacy"
    assert user_repo.last_login_user_id == "user_legacy"
    assert len(session_repo.created) == 1
