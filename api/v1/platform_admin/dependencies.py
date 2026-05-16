"""Dependencies for the OmInsights platform-admin API surface.

The URL contract remains `/v1/admin/*`, but the code package uses
`platform_admin` to make ownership explicit: these routes are for internal
OmInsights operators, not tenant business owners.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from container import get_container

if TYPE_CHECKING:
    from services.platform_admin.platform_admin_service import (
        PlatformAdminBusinessService,
        PlatformAdminUserService,
    )


def get_platform_admin_business_service() -> "PlatformAdminBusinessService":
    return get_container().platform_admin_business_service


def get_platform_admin_user_service() -> "PlatformAdminUserService":
    return get_container().platform_admin_user_service
