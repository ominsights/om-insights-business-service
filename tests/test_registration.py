"""
Tests for Registration Service.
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
        repo.get_by_whatsapp.return_value = None
        repo.exists.return_value = False
        repo.create.return_value = None
        return repo

    @pytest.fixture
    def mock_verification_service(self):
        """Create mock verification service."""
        service = AsyncMock()
        service.send_otp.return_value = True
        return service

    @pytest.fixture
    def registration_service(self, mock_business_repo, mock_verification_service):
        """Create registration service with mocks."""
        return RegistrationService(
            business_repo=mock_business_repo,
            verification_service=mock_verification_service,
        )

    @pytest.fixture
    def valid_request(self):
        """Create a valid registration request."""
        return RegisterBusinessRequest(
            business_name="Test Cafe",
            category="cafe",
            city="Hyderabad",
            area="Banjara Hills",
            whatsapp_number="+919876543210",
            owner_name="Test Owner",
            owner_email="test@example.com",
        )

    @pytest.mark.asyncio
    async def test_register_success(
        self,
        registration_service,
        mock_business_repo,
        mock_verification_service,
        valid_request,
    ):
        """Test successful business registration."""
        response = await registration_service.register(valid_request)

        assert response.business_id.startswith("test_cafe_hyd")
        assert response.status == BusinessStatus.DRAFT
        assert response.next_step == "otp_verification"
        assert response.otp_sent_to == "+919876543210"

        # Verify business was created
        mock_business_repo.create.assert_called_once()

        # Verify OTP was sent
        mock_verification_service.send_otp.assert_called_once()

    @pytest.mark.asyncio
    async def test_register_duplicate_whatsapp(
        self,
        registration_service,
        mock_business_repo,
        valid_request,
    ):
        """Test registration fails for duplicate WhatsApp number."""
        # Setup: WhatsApp already registered
        existing_business = Mock()
        existing_business.business_name = "Existing Business"
        mock_business_repo.get_by_whatsapp.return_value = existing_business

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

    @pytest.mark.asyncio
    async def test_phone_number_normalization(
        self,
        registration_service,
        mock_business_repo,
        mock_verification_service,
    ):
        """Test phone number normalization."""
        request = RegisterBusinessRequest(
            business_name="Test",
            category="cafe",
            city="Mumbai",
            area="Andheri",
            whatsapp_number="9876543210",  # Without country code
            owner_name="Owner",
        )

        response = await registration_service.register(request)

        # Phone should be normalized to +91
        assert response.otp_sent_to == "+919876543210"
