"""
Registration Service.

Handles business registration flow.
Uses shared_layer for logging.
"""

import sys

sys.path.insert(0, '..')

import re
from datetime import datetime
from typing import Tuple

from models.business import Business, BusinessStatus, Location, Contact, ToolConfig
from models.requests import RegisterBusinessRequest, RegisterBusinessResponse
from repositories.business_repository import BusinessRepository
from .verification_service import VerificationService
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")

# Category to domain/subdomain mapping
CATEGORY_MAPPING = {# Food & Beverage
    "cafe": ("food_beverage", "cafe"), "coffee shop": ("food_beverage", "cafe"),
    "restaurant": ("food_beverage", "restaurant"), "bar": ("food_beverage", "bar"), "pub": ("food_beverage", "bar"),
    "cloud kitchen": ("food_beverage", "cloud_kitchen"), "bakery": ("food_beverage", "bakery"),
    "juice bar": ("food_beverage", "cafe"), "smoothie bar": ("food_beverage", "cafe"),

    # Healthcare
    "clinic": ("healthcare", "clinic"), "hospital": ("healthcare", "hospital"), "pharmacy": ("healthcare", "pharmacy"),
    "diagnostic center": ("healthcare", "diagnostic"), "dental clinic": ("healthcare", "clinic"),

    # Services
    "salon": ("services", "salon"), "spa": ("services", "spa"), "gym": ("services", "gym"),
    "fitness center": ("services", "gym"),

    # Retail
    "fashion store": ("retail", "fashion"), "electronics store": ("retail", "electronics"),
    "grocery store": ("retail", "grocery"),

    # Professional Services
    "consultant": ("professional", "consultant"), "ca": ("professional", "consultant"),
    "lawyer": ("professional", "legal"), "tax consultant": ("professional", "consultant"), }


class RegistrationService:
    """
    Service for business registration.
    
    Handles the initial registration flow:
    1. Validate input
    2. Generate business_id
    3. Create business record (DRAFT status)
    4. Trigger OTP verification
    """

    def __init__(self, business_repo: BusinessRepository, verification_service: VerificationService, ):
        """Initialize with dependencies."""
        self._business_repo = business_repo
        self._verification_service = verification_service

    async def register(self, request: RegisterBusinessRequest, ) -> RegisterBusinessResponse:
        """
        Register a new business.
        
        Args:
            request: Registration request data
            
        Returns:
            Registration response with business_id and next steps
            
        Raises:
            ValueError: If validation fails or business already exists
        """
        # Check if WhatsApp number is already registered
        existing = self._business_repo.get_by_whatsapp(request.whatsapp_number)
        if existing:
            raise ValueError(f"WhatsApp number {request.whatsapp_number} is already registered "
                             f"to business: {existing.business_name}")

        # Generate business_id
        business_id = self._generate_business_id(request.business_name, request.city, )

        # Ensure unique business_id
        counter = 1
        base_id = business_id
        while self._business_repo.exists(business_id):
            business_id = f"{base_id}_{counter:03d}"
            counter += 1

        # Use domain/subdomain from request (sent by UI)
        # Fall back to category mapping only if not provided
        if hasattr(request, 'domain') and request.domain:
            domain = request.domain
        else:
            domain, _ = self._map_category(request.category)
        
        if hasattr(request, 'subdomain') and request.subdomain:
            subdomain = request.subdomain
        else:
            _, subdomain = self._map_category(request.category)

        # Create business entity
        # Get website and google URLs from request
        website_url = getattr(request, 'website_url', None)
        google_business_url = getattr(request, 'google_business_url', None)
        address = getattr(request, 'address', None)
        
        # Use email or owner_email
        owner_email = getattr(request, 'email', None) or getattr(request, 'owner_email', None)
        
        business = Business(
            business_id=business_id,
            business_name=request.business_name,
            domain=domain,
            subdomain=subdomain,
            category=request.category,
            location=Location(city=request.city, area=request.area, address=address),
            contact=Contact(
                phone=request.whatsapp_number,
                whatsapp=request.whatsapp_number,
                website=website_url,
                email=owner_email,
            ),
            owner_name=request.owner_name,
            owner_phone=request.whatsapp_number,
            owner_email=owner_email,
            tool_config=ToolConfig(),
            status=BusinessStatus.DRAFT,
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

        logger.info("Created business", business_id=business_id, business_name=request.business_name, )

        # Send OTP for verification
        otp_sent = await self._verification_service.send_otp(business_id=business_id,
            phone_number=request.whatsapp_number, business_name=request.business_name, )

        if not otp_sent:
            logger.warning("Failed to send OTP, but registration continues", business_id=business_id, )

        return RegisterBusinessResponse(business_id=business_id, status=BusinessStatus.DRAFT,
            next_step="otp_verification", otp_sent_to=request.whatsapp_number,
            message=(f"Registration started for {request.business_name}. "
                     f"Please verify your WhatsApp number with the OTP sent to {request.whatsapp_number}."), )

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

    def _map_category(self, category: str) -> Tuple[str, str]:
        """
        Map user-friendly category to domain/subdomain.
        
        Returns:
            Tuple of (domain, subdomain)
        """
        category_lower = category.lower().strip()

        if category_lower in CATEGORY_MAPPING:
            return CATEGORY_MAPPING[category_lower]

        # Default to food_beverage/cafe for unknown categories
        logger.warning("Unknown category, defaulting to food_beverage/cafe", category=category, )
        return ("food_beverage", "cafe")
