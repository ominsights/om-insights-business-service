"""Operator-control-plane services for OmInsights platform admins.

These services back the internal `/v1/admin/*` API surface. They keep admin
routes focused on HTTP concerns while centralizing cross-entity operations such
as business deletion plus user unlinking.
"""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

from models.business import BusinessStatus
from models.business.profile import UpdateBusinessRequest
from models.business.status import ChangeStatusRequest
from models.tools.config import ToolConfigRequest
from repositories.user_repository import UserRepository
from services.business_profile.profile_service import ProfileService
from services.business_profile.status_service import StatusService
from services.tools.tool_service import ToolService

logger = StructuredLogger.get_logger("business-service")


class PlatformAdminBusinessService:
    """Use cases for OmInsights staff managing tenant businesses."""

    def __init__(
        self,
        *,
        profile_service: ProfileService,
        status_service: StatusService,
        tool_service: ToolService,
        user_repo: UserRepository,
    ):
        self._profile_service = profile_service
        self._status_service = status_service
        self._tool_service = tool_service
        self._user_repo = user_repo

    def lookup_by_phone(self, phone_number: str) -> dict[str, Any] | None:
        """Find a business by phone for support workflows."""
        return self._profile_service.lookup_by_phone(phone_number)

    def list_businesses(
        self,
        *,
        status: str | None = None,
        domain: str | None = None,
        city: str | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "created_at",
        sort_order: str = "desc",
    ) -> dict[str, Any]:
        """Return the paginated business list used by the admin shell."""
        return self._profile_service.list_businesses(
            status=status,
            domain=domain,
            city=city,
            search=search,
            page=max(page, 1),
            page_size=min(page_size, 100),
            sort_by=sort_by,
            sort_order=sort_order,
        )

    def get_statistics(self) -> dict[str, Any]:
        """Return platform business statistics for the admin dashboard."""
        return self._profile_service.get_statistics()

    def get_business(self, business_id: str):
        """Return one tenant business profile."""
        return self._profile_service.get_profile(business_id)

    def update_business(self, business_id: str, request: UpdateBusinessRequest):
        """Update one tenant business profile from the admin shell."""
        return self._profile_service.update_profile(business_id, request)

    def change_status(self, business_id: str, request: ChangeStatusRequest):
        """Apply a validated business status transition."""
        return self._status_service.change_status(business_id, request)

    def bulk_change_status(
        self,
        *,
        business_ids: list[str],
        new_status: str,
        reason: str | None = None,
    ) -> dict[str, list[Any]]:
        """Apply the same status transition across a bounded set of businesses."""
        target_status = BusinessStatus(new_status)
        results: dict[str, list[Any]] = {"success": [], "failed": []}
        for business_id in business_ids:
            try:
                response = self.change_status(
                    business_id,
                    ChangeStatusRequest(new_status=target_status, reason=reason),
                )
                if response:
                    results["success"].append(business_id)
                else:
                    results["failed"].append(
                        {"business_id": business_id, "error": "Business not found"}
                    )
            except Exception as exc:
                results["failed"].append(
                    {"business_id": business_id, "error": str(exc)}
                )
        return results

    def delete_business(self, business_id: str) -> bool:
        """Soft-delete a business and unlink users that still point at it."""
        deleted = self._profile_service.delete_profile(business_id)
        if not deleted:
            return False
        unlinked_count = self._user_repo.unlink_business(business_id)
        logger.info(
            "Platform admin deleted business",
            business_id=business_id,
            unlinked_users=unlinked_count,
        )
        return True

    def get_tools(self, business_id: str):
        """Return tool configuration for one tenant business."""
        return self._tool_service.get_tools(business_id)

    def update_tools(self, business_id: str, request: ToolConfigRequest):
        """Update tool configuration for one tenant business."""
        return self._tool_service.update_tools(business_id, request)


class PlatformAdminUserService:
    """Use cases for OmInsights staff managing platform users."""

    def __init__(self, user_repo: UserRepository):
        self._user_repo = user_repo

    def list_users(
        self,
        *,
        role: str | None = None,
        status: str | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """Return paginated users with the stable admin response shape."""
        page = max(page, 1)
        page_size = min(page_size, 100)
        users, total = self._user_repo.list_users(
            role=role,
            status=status,
            search=search,
            page=page,
            page_size=page_size,
        )
        items = [
            {
                "user_id": doc.get("_id") or doc.get("user_id"),
                "email": doc.get("email"),
                "name": doc.get("name"),
                "phone": doc.get("phone"),
                "role": doc.get("role"),
                "status": doc.get("status"),
                "business_id": doc.get("business_id"),
                "is_verified": doc.get("is_verified", False),
                "created_at": doc.get("created_at"),
                "last_login": doc.get("last_login"),
            }
            for doc in users
        ]
        total_pages = (total + page_size - 1) // page_size
        return {
            "users": items,
            "pagination": {
                "page": page,
                "limit": page_size,
                "total": total,
                "total_pages": total_pages,
            },
        }

    def suspend_user(self, user_id: str) -> bool:
        """Suspend a user account through the repository-owned status update."""
        return self._user_repo.suspend_user(user_id) is not None
