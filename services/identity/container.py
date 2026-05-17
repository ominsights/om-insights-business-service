"""Identity wiring owned by the identity bounded area.

The root application container composes the modular monolith, but identity owns
how users, refresh sessions, OTPs, and auth flows are wired. During a future
Identity Service extraction, this is the file that becomes that service's local
composition root.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from container import Container
    from repositories.identity import OTPRepository, SessionRepository, UserRepository
    from services.identity.auth_service import AuthService
    from services.identity.registration_service import RegistrationService


class IdentityContainer:
    """Lazy identity dependencies scoped behind one owner-local boundary."""

    def __init__(self, root: "Container"):
        self._root = root
        self._user_repo = None
        self._session_repo = None
        self._otp_repo = None
        self._auth_service = None
        self._registration_service = None

    @property
    def user_repo(self) -> "UserRepository":
        if self._user_repo is None:
            from repositories.identity import UserRepository

            self._user_repo = UserRepository(
                self._root.mongodb,
                collection_name=self._root.settings.users_collection,
            )
        return self._user_repo

    @property
    def session_repo(self) -> "SessionRepository":
        if self._session_repo is None:
            from repositories.identity import SessionRepository

            self._session_repo = SessionRepository(
                self._root.mongodb,
                collection_name=self._root.settings.sessions_collection,
            )
        return self._session_repo

    @property
    def otp_repo(self) -> "OTPRepository":
        if self._otp_repo is None:
            from repositories.identity import OTPRepository

            self._otp_repo = OTPRepository(
                self._root.mongodb,
                collection_name=self._root.settings.otp_codes_collection,
            )
        return self._otp_repo

    @property
    def auth_service(self) -> "AuthService":
        if self._auth_service is None:
            from services.identity.auth_service import AuthService

            self._auth_service = AuthService(
                user_repo=self.user_repo,
                session_repo=self.session_repo,
                otp_repo=self.otp_repo,
                email_adapter=self._root.email_adapter,
                settings=self._root.settings,
                business_repo=self._root.business_profile.business_repo,
            )
        return self._auth_service

    @property
    def registration_service(self) -> "RegistrationService":
        if self._registration_service is None:
            from services.identity.registration_service import RegistrationService

            self._registration_service = RegistrationService(
                business_repo=self._root.business_profile.business_repo,
                user_repo=self.user_repo,
                project_service=self._root.documents.project_service,
                auth_service=self.auth_service,
            )
        return self._registration_service
