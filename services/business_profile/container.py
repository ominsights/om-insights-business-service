"""Business profile wiring owned by the business-profile bounded area.

Business profile is the tenant/workspace identity slice, not vertical depth.
Keeping its dependencies local makes a future Business Profile Service split
mostly a runtime/API decision instead of a broad code rewrite.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from container import Container
    from repositories.business_profile import BusinessRepository
    from services.business_profile.profile_service import ProfileService
    from services.business_profile.status_service import StatusService


class BusinessProfileContainer:
    """Lazy business-profile dependencies behind one local composition root."""

    def __init__(self, root: "Container"):
        self._root = root
        self._business_repo = None
        self._profile_service = None
        self._status_service = None

    @property
    def business_repo(self) -> "BusinessRepository":
        if self._business_repo is None:
            from repositories.business_profile import BusinessRepository

            self._business_repo = BusinessRepository(
                self._root.mongodb,
                collection_name=self._root.settings.businesses_collection,
            )
        return self._business_repo

    @property
    def profile_service(self) -> "ProfileService":
        if self._profile_service is None:
            from services.business_profile.profile_service import ProfileService

            self._profile_service = ProfileService(
                self.business_repo,
                effective_plan_resolver_factory=lambda: self._root.billing_entitlements.entitlement_service,
            )
        return self._profile_service

    @property
    def status_service(self) -> "StatusService":
        if self._status_service is None:
            from services.business_profile.status_service import StatusService

            self._status_service = StatusService(self.business_repo)
        return self._status_service
