"""
Tests for Registration Service.

Updated for simplified flow (Jan 2026):
- No WhatsApp/Gupshup/OTP verification
- Business goes ACTIVE immediately on registration
- Phone field replaces whatsapp_number
"""

from unittest.mock import Mock

import pytest

from models.business_profile import BusinessStatus
from models.business_profile.registration import RegisterBusinessRequest
from services.business_profile.domain_catalog_service import (
    UnsupportedRegistrationDomainError,
    get_domain_catalog,
)
from services.identity.registration_service import RegistrationService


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
            business_name="Test Law Firm",
            domain="legal",
            subdomain="litigation",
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

        assert response.business_id.startswith("test_law_firm_hyd")
        assert response.status == BusinessStatus.ACTIVE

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

    def test_domain_catalog_exposes_only_legal_launch_domain(self):
        """Owner registration should only advertise the currently supported product domain."""
        catalog = get_domain_catalog()

        assert [domain["id"] for domain in catalog["domains"]] == ["legal"]
        assert {subdomain["id"] for subdomain in catalog["domains"][0]["subdomains"]} == {
            "general",
            "litigation",
            "corporate",
            "tax_advisory",
        }

    @pytest.mark.asyncio
    async def test_register_persists_legal_selection(self, registration_service, mock_business_repo):
        """Test owner registration stores the selected Legal specialization."""
        request = RegisterBusinessRequest(
            business_name="No Category Firm",
            domain="legal",
            subdomain="litigation",
            city="Hyderabad",
            area="Banjara Hills",
            phone="+919876543211",
            owner_name="Test Owner",
            owner_email="test@example.com",
        )

        response = await registration_service.register(request)

        assert response.status == BusinessStatus.ACTIVE
        created_business = mock_business_repo.create.call_args.args[0]
        assert created_business.domain == "legal"
        assert created_business.subdomain == "litigation"
        assert created_business.category == "litigation"

    @pytest.mark.asyncio
    async def test_register_rejects_unsupported_launch_domain(
        self,
        registration_service,
        mock_business_repo,
    ):
        """Direct API callers cannot create unsupported non-Legal workspaces."""
        request = RegisterBusinessRequest(
            business_name="Audit Firm",
            domain="ca",
            subdomain="audit",
            city="Hyderabad",
            area="Banjara Hills",
            phone="+919876543212",
            owner_name="Test Owner",
            owner_email="test@example.com",
        )

        with pytest.raises(UnsupportedRegistrationDomainError):
            await registration_service.register(request)

        mock_business_repo.create.assert_not_called()

    @pytest.mark.asyncio
    async def test_register_rejects_unsupported_legal_subdomain(
        self,
        registration_service,
        mock_business_repo,
    ):
        """Legal registration accepts only launch-catalog Legal specializations."""
        request = RegisterBusinessRequest(
            business_name="Legal Audit Firm",
            domain="legal",
            subdomain="audit",
            city="Hyderabad",
            area="Banjara Hills",
            phone="+919876543213",
            owner_name="Test Owner",
            owner_email="test@example.com",
        )

        with pytest.raises(UnsupportedRegistrationDomainError):
            await registration_service.register(request)

        mock_business_repo.create.assert_not_called()
