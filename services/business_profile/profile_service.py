"""
Profile Service.

Handles business profile CRUD operations.
Uses shared_layer for logging.
"""

from collections.abc import Callable
from typing import Any, Optional

from shared_layer.logging import StructuredLogger

from models.business_profile import Business
from models.business_profile.profile import BusinessResponse, UpdateBusinessRequest
from repositories.business_profile import BusinessRepository

logger = StructuredLogger.get_logger("business-service")


class ProfileService:
    """
    Service for business profile management.

    Handles:
    1. Get business profile
    2. Update business profile
    3. Delete business (soft delete)
    """

    def __init__(
        self,
        business_repo: BusinessRepository,
        *,
        effective_plan_resolver_factory: Callable[[], Any] | None = None,
    ):
        """Initialize with dependencies."""
        self._business_repo = business_repo
        self._effective_plan_resolver_factory = effective_plan_resolver_factory
        self._effective_plan_resolver = None

    def get_profile(self, business_id: str) -> Optional[BusinessResponse]:
        """
        Get a business profile.

        Args:
                business_id: Business identifier

        Returns:
                Business profile if found, None otherwise
        """
        business = self._business_repo.get_by_id(business_id)

        if not business:
            return None

        return self._to_response(business)

    def get_owner_profile(self, business_id: str, *, user_id: str | None = None) -> Optional[BusinessResponse]:
        """Get the owner-facing business profile with authoritative billing plan."""
        business = self._business_repo.get_by_id(business_id)

        if not business:
            return None

        return self._to_response(
            business,
            plan_override=self._effective_plan_for_owner(business, user_id=user_id),
        )

    def update_profile(
        self,
        business_id: str,
        request: UpdateBusinessRequest,
    ) -> Optional[BusinessResponse]:
        """
        Update a business profile.

        Args:
                business_id: Business to update
                request: Update request with fields to change

        Returns:
                Updated business profile if found, None otherwise
        """
        # Build update dict from non-None fields
        updates = {}

        if request.business_name is not None:
            updates["business_name"] = request.business_name

        if request.category is not None:
            updates["category"] = request.category

        # Location updates
        location_updates = {}
        if request.city is not None:
            location_updates["location.city"] = request.city
        if request.area is not None:
            location_updates["location.area"] = request.area
        if request.address is not None:
            location_updates["location.address"] = request.address
        if request.landmark is not None:
            location_updates["location.landmark"] = request.landmark
        if request.pincode is not None:
            location_updates["location.pincode"] = request.pincode

        updates.update(location_updates)

        # Contact updates
        if request.phone is not None:
            updates["contact.phone"] = request.phone
        if request.email is not None:
            updates["contact.email"] = request.email
        if request.website is not None:
            updates["contact.website"] = request.website

        # Owner updates
        if request.owner_name is not None:
            updates["owner_name"] = request.owner_name
        if request.owner_email is not None:
            updates["owner_email"] = request.owner_email

        if not updates:
            # No updates provided, just return current profile
            return self.get_profile(business_id)

        business = self._business_repo.update(business_id, updates)

        if business:
            logger.info("Updated business profile", business_id=business_id)
            return self._to_response(business)

        return None

    def update_owner_profile(
        self,
        business_id: str,
        request: UpdateBusinessRequest,
        *,
        user_id: str | None = None,
    ) -> Optional[BusinessResponse]:
        """Update the owner-facing profile and return authoritative billing plan."""
        updated = self.update_profile(business_id, request)
        if not updated:
            return None
        return self.get_owner_profile(business_id, user_id=user_id)

    def delete_profile(self, business_id: str) -> bool:
        """
        Soft delete a business.

        Args:
                business_id: Business to delete

        Returns:
                True if deleted, False if not found
        """
        deleted = self._business_repo.soft_delete(business_id)

        if deleted:
            logger.info("Deleted business", business_id=business_id)

        return deleted

    def _to_response(self, business: Business, *, plan_override: str | None = None) -> BusinessResponse:
        """Convert Business entity to response model."""
        return BusinessResponse(
            business_id=business.business_id,
            business_name=business.business_name,
            category=business.category,
            domain=business.domain,
            subdomain=business.subdomain,
            location=business.location,
            contact=business.contact,
            owner_name=business.owner_name,
            owner_email=business.owner_email,
            status=business.status,
            tool_config=business.tool_config,
            plan=plan_override or business.plan,
            created_at=business.created_at,
            updated_at=business.updated_at,
            activated_at=business.activated_at,
        )

    def _effective_plan_for_owner(self, business: Business, *, user_id: str | None) -> str:
        """Return billing-owned plan truth for owner-facing profile reads."""
        resolver = self._get_effective_plan_resolver()
        if not resolver:
            return business.plan
        plan_code, _, _, _ = resolver.resolve_effective_plan(
            business.business_id,
            user_id=user_id,
            legacy_plan=business.plan,
        )
        return getattr(plan_code, "value", str(plan_code))

    def _get_effective_plan_resolver(self) -> Any | None:
        if not self._effective_plan_resolver_factory:
            return None
        if self._effective_plan_resolver is None:
            self._effective_plan_resolver = self._effective_plan_resolver_factory()
        return self._effective_plan_resolver

    def list_businesses(
        self,
        status: Optional[str] = None,
        domain: Optional[str] = None,
        city: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 10,
        sort_by: str = "created_at",
        sort_order: str = "desc",
    ) -> dict:
        """
        List businesses with filters and pagination.

        Args:
                status: Filter by status
                domain: Filter by domain
                city: Filter by city
                search: Search by business name or ID
                page: Page number (1-indexed)
                page_size: Items per page
                sort_by: Field to sort by
                sort_order: Sort order (asc or desc)

        Returns:
                Dictionary with businesses list and pagination info
        """
        from models.business_profile.admin import BusinessListItem

        businesses, total = self._business_repo.list_businesses(
            status=status,
            domain=domain,
            city=city,
            search=search,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_order=sort_order,
        )

        # Convert to list items
        items = []
        for doc in businesses:
            items.append(
                BusinessListItem(
                    business_id=doc["_id"],
                    business_name=doc["business_name"],
                    category=doc["category"],
                    domain=doc["domain"],
                    subdomain=doc["subdomain"],
                    city=doc["location"]["city"],
                    area=doc["location"]["area"],
                    phone=doc.get("contact", {}).get("phone", ""),
                    status=doc["status"],
                    created_at=doc["created_at"],
                )
            )

        total_pages = (total + page_size - 1) // page_size

        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        }

    def get_statistics(self) -> dict:
        """
        Get business statistics for dashboard.

        Returns:
                Dictionary with statistics
        """
        return self._business_repo.get_statistics()

    def lookup_by_phone(self, phone_number: str) -> Optional[dict]:
        """
        Lookup business by phone number.

        Args:
                phone_number: Phone number to search

        Returns:
                Business info if found, None otherwise
        """
        business = self._business_repo.get_by_phone(phone_number)

        if not business:
            return None

        return {
            "found": True,
            "business_id": business.business_id,
            "business_name": business.business_name,
            "status": business.status,
        }
