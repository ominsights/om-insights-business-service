"""Route-facing authentication and account service facade."""

from __future__ import annotations

from datetime import timedelta

from adapters.email_adapter import EmailAdapter
from config.settings import Settings
from repositories.business_repository import BusinessRepository
from repositories.user_repository import OTPRepository, SessionRepository, UserRepository
from security.jwt_provider import JWTProvider
from services.identity.auth.account import AuthAccountMixin
from services.identity.auth.registration import AuthRegistrationMixin
from services.identity.auth.sessions import AuthSessionsMixin
from services.identity.auth.tokens import AuthTokensMixin


class AuthService(
    AuthRegistrationMixin,
    AuthSessionsMixin,
    AuthAccountMixin,
    AuthTokensMixin,
):
    """Coordinates identity, token, OTP, and account operations."""

    def __init__(
        self,
        user_repo: UserRepository,
        session_repo: SessionRepository,
        otp_repo: OTPRepository,
        email_adapter: EmailAdapter,
        settings: Settings,
        business_repo: BusinessRepository,
    ):
        self._user_repo = user_repo
        self._session_repo = session_repo
        self._otp_repo = otp_repo
        self._email_adapter = email_adapter
        self._settings = settings
        self._business_repo = business_repo

        # JWT settings
        self._jwt_provider = JWTProvider(settings)
        self._access_token_expire = timedelta(
            minutes=max(int(settings.access_token_expire_minutes), 1)
        )
        self._refresh_token_expire = timedelta(
            days=max(int(settings.refresh_token_expire_days), 1)
        )
