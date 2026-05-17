"""Platform-admin wiring for internal operator workflows."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from container import Container
    from services.platform_admin.platform_admin_service import PlatformAdminBusinessService, PlatformAdminUserService


class PlatformAdminContainer:
    """Lazy platform-admin services behind one local composition root."""

    def __init__(self, root: "Container"):
        self._root = root
        self._business_service = None
        self._user_service = None

    @property
    def business_service(self) -> "PlatformAdminBusinessService":
        if self._business_service is None:
            from services.platform_admin.platform_admin_service import PlatformAdminBusinessService

            self._business_service = PlatformAdminBusinessService(
                profile_service=self._root.business_profile.profile_service,
                status_service=self._root.business_profile.status_service,
                tool_config_service=self._root.tools.tool_config_service,
                user_repo=self._root.identity.user_repo,
            )
        return self._business_service

    @property
    def user_service(self) -> "PlatformAdminUserService":
        if self._user_service is None:
            from services.platform_admin.platform_admin_service import PlatformAdminUserService

            self._user_service = PlatformAdminUserService(self._root.identity.user_repo)
        return self._user_service
