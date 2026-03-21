"""
Tests for Registration Service.

Updated for simplified flow (Jan 2026):
- No WhatsApp/Gupshup/OTP verification
- Business goes ACTIVE immediately on registration
- Phone field replaces whatsapp_number
"""

import pytest
from unittest.mock import Mock, AsyncMock, patch

from models.business import Business, BusinessStatus
from models.requests import RegisterBusinessRequest
from services.registration_service import RegistrationService


class TestRegistrationService:
    """Tests for RegistrationService."""

    @pytest.fixture
    def mock_business_repo(self):
        """Create mock business repository."""
        repo = Mock()
        repo.get_by_phone.return_value = None
        repo.exists.return_value = False
        repo.create.return_value = None
        return repo

    @pytest.fixture
    def registration_service(self, mock_business_repo):
        """Create registration service with mocks."""
        return RegistrationService(
            business_repo=mock_business_repo,
        )

    @pytest.fixture
    def valid_request(self):
        """Create a valid registration request."""
        return RegisterBusinessRequest(
            business_name="Test Cafe",
            category="cafe",
            city="Hyderabad",
            area="Banjara Hills",
            phone="+919876543210",
            owner_name="Test Owner",
            owner_email="test@example.com",
        )

    @pytest.mark.asyncio
    async def test_register_success(
        self,
        registration_service,
        mock_business_repo,
        valid_request,
    ):
        """Test successful business registration."""
        response = await registration_service.register(valid_request)

        assert response.business_id.startswith("test_cafe_hyd")
        assert response.status == BusinessStatus.DRAFT

        # Verify business was created
        mock_business_repo.create.assert_called_once()

    @pytest.mark.asyncio
    async def test_register_duplicate_phone(
        self,
        registration_service,
        mock_business_repo,
        valid_request,
    ):
        """Test registration fails for duplicate phone number."""
        existing_business = Mock()
        existing_business.business_name = "Existing Business"
        mock_business_repo.get_by_phone.return_value = existing_business

        with pytest.raises(ValueError) as exc_info:
            await registration_service.register(valid_request)

        assert "already registered" in str(exc_info.value)

    def test_generate_business_id(self, registration_service):
        """Test business ID generation."""
        business_id = registration_service._generate_business_id(
            "Drunken Monkey",
            "Hyderabad",
        )

        assert business_id == "drunken_monkey_hyd_001"

    def test_generate_business_id_special_chars(self, registration_service):
        """Test business ID generation with special characters."""
        business_id = registration_service._generate_business_id(
            "Café & Bar!",
            "New Delhi",
        )

        assert business_id == "caf_bar_new_001"

    def test_map_category_known(self, registration_service):
        """Test category mapping for known categories."""
        domain, subdomain = registration_service._map_category("cafe")
        assert domain == "food_beverage"
        assert subdomain == "cafe"

        domain, subdomain = registration_service._map_category("clinic")
        assert domain == "healthcare"
        assert subdomain == "clinic"

    def test_map_category_unknown(self, registration_service):
        """Test category mapping for unknown categories."""
        domain, subdomain = registration_service._map_category("unknown_category")
        
        # Should default to food_beverage/cafe
        assert domain == "food_beverage"
        assert subdomain == "cafe"
