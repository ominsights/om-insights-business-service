"""
Registration Service.

Handles business registration flow.
Uses shared_layer for logging.
"""

import re
from typing import Any

from shared_layer.logging import StructuredLogger

from models.business import Business, BusinessStatus, Contact, Location, ToolConfig
from models.business.registration import RegisterBusinessRequest, RegisterBusinessResponse
from repositories.business_repository import BusinessRepository
from services.domain_catalog_service import map_category, normalize_subdomain

logger = StructuredLogger.get_logger("business-service")


class UserAlreadyHasBusinessError(ValueError):
    """Raised when an authenticated user tries to register a second business."""


class RegistrationService:
    """
    Service for business registration.

    Handles the initial registration flow:
    1. Validate input
    2. Generate business_id
    3. Create business record (DRAFT status)
    4. Trigger OTP verification
    """

    def __init__(
        self,
        business_repo: BusinessRepository,
        user_repo=None,
        project_service=None,
        auth_service=None,
    ):
        """Initialize with dependencies."""
        self._business_repo = business_repo
        self._user_repo = user_repo
        self._project_service = project_service
        self._auth_service = auth_service

    async def register_for_authenticated_user(
        self,
        request: RegisterBusinessRequest,
        *,
        current_user: dict[str, Any],
    ) -> dict[str, Any]:
        """Create a business, link it to the current user, and return fresh tokens.

        This is the browser registration workflow. Keeping it here prevents the
        route from touching repositories, project bootstrapping, or private auth
        token helpers directly.
        """
        if current_user.get("business_id"):
            raise UserAlreadyHasBusinessError("You already have a registered business")
        if not (self._user_repo and self._project_service and self._auth_service):
            raise RuntimeError(
                "RegistrationService is missing authenticated-flow dependencies"
            )

        response = await self.register(request)
        user_id = current_user["sub"]
        self._user_repo.link_business(user_id, response.business_id)
        updated_user = self._user_repo.get_by_id(user_id)
        self._project_service.create_default_project(response.business_id)
        tokens = self._auth_service.issue_tokens_for_user(updated_user)

        logger.info(
            "User registered business - set to ACTIVE immediately",
            component="RegistrationService",
            operation="register_for_authenticated_user_complete",
            user_id=user_id,
            business_id=response.business_id,
        )
        return {
            "success": True,
            "message": "Welcome! Your business is ready. Start using AI tools now.",
            "data": {
                "business_id": response.business_id,
                "status": "active",
                "next_step": "dashboard",
                **tokens,
            },
        }

    async def register(
        self,
        request: RegisterBusinessRequest,
    ) -> RegisterBusinessResponse:
        """
        Register a new business.

        Args:
                request: Registration request data

        Returns:
                Registration response with business_id and next steps

        Raises:
                ValueError: If validation fails or business already exists
        """
        # Check if phone number is already registered
        existing = self._business_repo.get_by_phone(request.phone)
        if existing:
            raise ValueError(
                f"Phone number {request.phone} is already registered "
                f"to business: {existing.business_name}"
            )

        # Generate business_id
        business_id = self._generate_business_id(
            request.business_name,
            request.city,
        )

        # Ensure unique business_id
        counter = 1
        base_id = business_id
        while self._business_repo.exists(business_id):
            business_id = f"{base_id}_{counter:03d}"
            counter += 1

        # Use domain/subdomain from request. Legacy category is accepted only
        # as a fallback for older clients.
        legacy_domain, legacy_subdomain = map_category(request.category)
        if getattr(request, "domain", None):
            domain = request.domain
        else:
            domain = legacy_domain

        if getattr(request, "subdomain", None):
            subdomain = normalize_subdomain(domain, request.subdomain)
        else:
            subdomain = normalize_subdomain(domain, legacy_subdomain)
        category = getattr(request, "category", None) or subdomain

        # Create business entity
        # Get website and google URLs from request
        website_url = getattr(request, "website_url", None)
        google_business_url = getattr(request, "google_business_url", None)
        address = getattr(request, "address", None)

        # Use email or owner_email
        owner_email = getattr(request, "email", None) or getattr(
            request, "owner_email", None
        )

        business = Business(
            business_id=business_id,
            business_name=request.business_name,
            domain=domain,
            subdomain=subdomain,
            category=category,
            location=Location(city=request.city, area=request.area, address=address),
            contact=Contact(
                phone=request.phone,
                website=website_url,
                email=owner_email,
            ),
            owner_name=request.owner_name,
            owner_phone=request.phone,
            owner_email=owner_email,
            tool_config=ToolConfig(),
            status=BusinessStatus.ACTIVE,
            data_sources={
                "website_url": website_url,
                "google_business_url": google_business_url,
                "website_crawled": False,
                "google_maps_synced": False,
                "manual_entry": False,
                "documents": [],
            },
        )

        # Save to database
        self._business_repo.create(business)

        logger.info(
            "Created business",
            business_id=business_id,
            business_name=request.business_name,
        )

        return RegisterBusinessResponse(
            business_id=business_id,
            status=BusinessStatus.ACTIVE,
            next_step="dashboard",
            message=f"Welcome! {request.business_name} is ready. Start using AI tools now.",
        )

    def _generate_business_id(self, business_name: str, city: str) -> str:
        """
        Generate a unique business ID.

        Format: {business_name_slug}_{city_slug}_{sequence}
        Example: drunken_monkey_hyd_001
        """
        # Slugify business name
        name_slug = self._slugify(business_name)[:20]

        # Slugify city (first 3 chars)
        city_slug = self._slugify(city)[:3]

        return f"{name_slug}_{city_slug}_001"

    def _slugify(self, text: str) -> str:
        """Convert text to URL-safe slug."""
        # Lowercase
        text = text.lower()

        # Replace spaces and special chars with underscore
        text = re.sub(r"[^a-z0-9]+", "_", text)

        # Remove leading/trailing underscores
        text = text.strip("_")

        return text

    def _map_category(self, category: str):
        """Legacy wrapper for tests/older callers. Domain catalog service owns mapping."""
        return map_category(category)
