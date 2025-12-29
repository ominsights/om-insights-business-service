"""
Real Integration Tests for Business Service APIs.

Tests against actual MongoDB with Drunken Monkey test data.
Creates a test database/collections and cleans up after tests.

Run with: pytest tests/test_real_integration.py -v -s

Environment:
  MONGODB_URI - MongoDB connection string (uses real DB)
  TEST_DB_NAME - Test database name (default: test_business_service)
"""

import sys
sys.path.insert(0, '..')

import os
import pytest
import asyncio
from datetime import datetime
from typing import Optional

# Configure test environment
os.environ['MONGODB_URI'] = 'mongodb+srv://ominsights1:xIbYfjmt4lvQebmP@ominsightscluster1.x9cy7ib.mongodb.net/'
os.environ['MONGODB_DATABASE'] = 'test_business_service'
os.environ['BUSINESSES_COLLECTION'] = 'test_businesses'
os.environ['VERIFICATIONS_COLLECTION'] = 'test_verifications'
os.environ['PHONE_MAPPING_COLLECTION'] = 'test_phone_mapping'
os.environ['GUPSHUP_API_KEY'] = 'test_key_not_real'
os.environ['GUPSHUP_APP_NAME'] = 'TestApp'
os.environ['ENVIRONMENT'] = 'test'
os.environ['LOG_LEVEL'] = 'WARNING'

from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, patch


# ═══════════════════════════════════════════════════════════════════════════════
# TEST DATA - Drunken Monkey Cafe & Friends
# ═══════════════════════════════════════════════════════════════════════════════

DRUNKEN_MONKEY = {
    "business_name": "Drunken Monkey Cafe",
    "category": "cafe",
    "city": "Hyderabad",
    "area": "Jubilee Hills",
    "whatsapp_number": "+919876500001",
    "owner_name": "Rahul Sharma",
    "owner_email": "rahul@drunkenmonkey.in",
    "website_url": "https://drunkenmonkey.in",
}

APOLLO_CLINIC = {
    "business_name": "Apollo Clinic Banjara",
    "category": "clinic",
    "city": "Hyderabad",
    "area": "Banjara Hills",
    "whatsapp_number": "+919876500002",
    "owner_name": "Dr. Priya Patel",
    "owner_email": "priya@apolloclinic.in",
}

URBAN_SALON = {
    "business_name": "Urban Salon & Spa",
    "category": "salon",
    "city": "Mumbai",
    "area": "Bandra West",
    "whatsapp_number": "+919876500003",
    "owner_name": "Amit Kumar",
}

PROFILE_UPDATE = {
    "address": "Road No. 36, Jubilee Hills",
    "landmark": "Near KBR Park",
    "pincode": "500033",
    "website": "https://www.drunkenmonkey.in",
}

# Store business IDs across tests
_test_state = {
    "drunken_monkey_id": None,
    "apollo_clinic_id": None,
    "urban_salon_id": None,
}


# ═══════════════════════════════════════════════════════════════════════════════
# FIXTURES
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.fixture(scope="module")
def mock_gupshup():
    """Mock Gupshup to avoid real WhatsApp API calls."""
    mock = AsyncMock()
    mock.send_otp.return_value = True
    mock.send_welcome_message.return_value = True
    return mock


@pytest.fixture(scope="module")
def client(mock_gupshup):
    """
    Create test client with real MongoDB but mocked Gupshup.
    
    Uses module scope to reuse connection across tests.
    """
    # Clear any cached settings/containers
    from config.settings import get_settings
    get_settings.cache_clear()
    
    from api.dependencies import get_container
    get_container.cache_clear()
    
    # Patch only Gupshup (keep real MongoDB)
    with patch('adapters.gupshup_adapter.httpx.AsyncClient'):
        from app import app
        from api.dependencies import get_container
        
        # Get container and inject mock gupshup
        container = get_container()
        container._gupshup = mock_gupshup
        
        yield TestClient(app)


@pytest.fixture(scope="module")
def mongodb():
    """Get MongoDB adapter for direct database operations."""
    from api.dependencies import get_container
    return get_container().mongodb


@pytest.fixture(scope="module", autouse=True)
def setup_and_cleanup(mongodb):
    """Setup test collections and cleanup after all tests."""
    print("\n" + "="*60)
    print("SETTING UP TEST DATABASE")
    print("="*60)
    
    # Collections to clean
    collections = [
        'test_businesses',
        'test_verifications', 
        'test_phone_mapping',
    ]
    
    # Clean before tests
    for coll in collections:
        try:
            mongodb.db[coll].delete_many({})
            print(f"  ✓ Cleaned collection: {coll}")
        except Exception as e:
            print(f"  ! Could not clean {coll}: {e}")
    
    print("="*60 + "\n")
    
    yield
    
    # Clean after tests
    print("\n" + "="*60)
    print("CLEANING UP TEST DATABASE")
    print("="*60)
    
    for coll in collections:
        try:
            mongodb.db[coll].delete_many({})
            print(f"  ✓ Cleaned collection: {coll}")
        except Exception as e:
            print(f"  ! Could not clean {coll}: {e}")
    
    print("="*60 + "\n")


# ═══════════════════════════════════════════════════════════════════════════════
# HEALTH CHECK TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestHealthEndpoints:
    """Test health check endpoints."""
    
    def test_root_endpoint(self, client):
        """Test root endpoint returns service info."""
        r = client.get("/")
        
        assert r.status_code == 200
        data = r.json()
        assert data["service"] == "business-service"
        assert data["status"] == "running"
        print("✓ Root endpoint OK")
    
    def test_health_endpoint(self, client):
        """Test health check endpoint."""
        r = client.get("/health")
        
        assert r.status_code == 200
        assert r.json()["status"] == "healthy"
        print("✓ Health endpoint OK")
    
    def test_api_health_endpoint(self, client):
        """Test business API health endpoint."""
        r = client.get("/v1/business/health")
        
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "healthy"
        print("✓ API health endpoint OK")


# ═══════════════════════════════════════════════════════════════════════════════
# REGISTRATION TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestRegistration:
    """Test business registration endpoints."""
    
    def test_register_drunken_monkey(self, client):
        """Test registering Drunken Monkey Cafe."""
        r = client.post("/v1/business/register", json=DRUNKEN_MONKEY)
        
        assert r.status_code == 201  # Created
        data = r.json()
        
        assert "drunken_monkey" in data["business_id"]
        assert data["status"] == "draft"
        assert data["next_step"] == "otp_verification"
        assert data["otp_sent_to"] == "+919876500001"
        
        print(f"✓ Registered: {data['business_id']}")
        
        # Store for later tests
        _test_state["drunken_monkey_id"] = data["business_id"]
    
    def test_register_apollo_clinic(self, client):
        """Test registering Apollo Clinic (healthcare domain)."""
        r = client.post("/v1/business/register", json=APOLLO_CLINIC)
        
        assert r.status_code == 201
        data = r.json()
        
        assert "apollo_clinic" in data["business_id"]
        assert data["status"] == "draft"
        
        print(f"✓ Registered: {data['business_id']}")
        _test_state["apollo_clinic_id"] = data["business_id"]
    
    def test_register_urban_salon(self, client):
        """Test registering Urban Salon (services domain)."""
        r = client.post("/v1/business/register", json=URBAN_SALON)
        
        assert r.status_code == 201
        data = r.json()
        
        assert "urban_salon" in data["business_id"]
        
        print(f"✓ Registered: {data['business_id']}")
        _test_state["urban_salon_id"] = data["business_id"]
    
    def test_register_duplicate_phone_rejected(self, client):
        """Test duplicate phone number is rejected."""
        r = client.post("/v1/business/register", json={
            **DRUNKEN_MONKEY,
            "business_name": "Duplicate Cafe",
        })
        
        assert r.status_code == 409  # Conflict
        print("✓ Duplicate phone rejected")
    
    def test_register_phone_normalization(self, client):
        """Test phone number normalization (10 digits → +91)."""
        r = client.post("/v1/business/register", json={
            "business_name": "Test Normalization Cafe",
            "category": "cafe",
            "city": "Delhi",
            "area": "Connaught Place",
            "whatsapp_number": "9876500004",  # Without +91
            "owner_name": "Test Owner",
        })
        
        assert r.status_code == 201
        assert r.json()["otp_sent_to"] == "+919876500004"
        print("✓ Phone normalization works")
    
    def test_register_invalid_phone_rejected(self, client):
        """Test invalid phone number is rejected."""
        r = client.post("/v1/business/register", json={
            **DRUNKEN_MONKEY,
            "whatsapp_number": "123",
        })
        
        assert r.status_code == 422
        print("✓ Invalid phone rejected")


# ═══════════════════════════════════════════════════════════════════════════════
# OTP VERIFICATION TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestOTPVerification:
    """Test OTP verification endpoints."""
    
    def test_verify_otp_wrong_code(self, client):
        """Test OTP verification with wrong code."""
        business_id = _test_state.get('drunken_monkey_id') or 'drunken_monkey_hyd_001'
        
        r = client.post("/v1/business/verify-otp", json={
            "business_id": business_id,
            "otp": "000000",  # Wrong OTP
        })
        
        assert r.status_code == 200
        data = r.json()
        assert data["success"] is False
        print(f"✓ Wrong OTP rejected: {data['message'][:40]}...")
    
    def test_verify_otp_nonexistent_business(self, client):
        """Test OTP verification for non-existent business."""
        r = client.post("/v1/business/verify-otp", json={
            "business_id": "nonexistent_business_xyz",
            "otp": "123456",
        })
        
        assert r.status_code == 200
        data = r.json()
        assert data["success"] is False
        assert "no pending" in data["message"].lower()
        print("✓ Non-existent business handled")
    
    def test_resend_otp(self, client):
        """Test resend OTP endpoint."""
        business_id = _test_state.get('drunken_monkey_id') or 'drunken_monkey_hyd_001'
        
        r = client.post(f"/v1/business/{business_id}/resend-otp")
        
        # Should succeed (business exists, not yet verified)
        # Note: Returns 200 with success=true or 400 with error
        assert r.status_code in [200, 400]
        print(f"✓ Resend OTP endpoint works (status: {r.status_code})")
    
    def test_resend_otp_not_found(self, client):
        """Test resend OTP for non-existent business."""
        r = client.post("/v1/business/nonexistent_xyz/resend-otp")
        
        # Returns 400 with "Business not found" message
        assert r.status_code == 400
        print("✓ Resend OTP returns 400 for non-existent")


# ═══════════════════════════════════════════════════════════════════════════════
# PROFILE MANAGEMENT TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestProfileManagement:
    """Test business profile CRUD operations."""
    
    def test_get_profile(self, client):
        """Test getting business profile."""
        business_id = _test_state.get('drunken_monkey_id')
        if not business_id:
            pytest.skip("No business_id from registration test")
        
        r = client.get(f"/v1/business/{business_id}")
        
        assert r.status_code == 200
        data = r.json()
        
        assert data["business_id"] == business_id
        assert data["business_name"] == "Drunken Monkey Cafe"
        assert data["domain"] == "food_beverage"
        assert data["subdomain"] == "cafe"
        assert data["status"] == "draft"
        
        print(f"✓ Got profile: {data['business_name']}")
    
    def test_get_profile_not_found(self, client):
        """Test getting non-existent profile."""
        r = client.get("/v1/business/nonexistent_xyz")
        
        assert r.status_code == 404
        print("✓ Profile 404 for non-existent")
    
    def test_update_profile(self, client):
        """Test updating business profile."""
        business_id = _test_state.get('drunken_monkey_id')
        if not business_id:
            pytest.skip("No business_id from registration test")
        
        r = client.put(f"/v1/business/{business_id}", json=PROFILE_UPDATE)
        
        assert r.status_code == 200
        data = r.json()
        
        assert data["location"]["address"] == "Road No. 36, Jubilee Hills"
        assert data["location"]["landmark"] == "Near KBR Park"
        assert data["location"]["pincode"] == "500033"
        
        print(f"✓ Updated profile with address")
    
    def test_update_profile_not_found(self, client):
        """Test updating non-existent profile."""
        r = client.put("/v1/business/nonexistent_xyz", json=PROFILE_UPDATE)
        
        assert r.status_code == 404
        print("✓ Update 404 for non-existent")


# ═══════════════════════════════════════════════════════════════════════════════
# STATUS MANAGEMENT TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestStatusManagement:
    """Test business status transitions."""
    
    def test_change_status_draft_to_pending(self, client):
        """Test changing status from draft to pending."""
        business_id = _test_state.get('drunken_monkey_id')
        if not business_id:
            pytest.skip("No business_id from registration test")
        
        r = client.post(f"/v1/business/{business_id}/status", json={
            "new_status": "pending",
        })
        
        assert r.status_code == 200
        data = r.json()
        
        assert data["previous_status"] == "draft"
        assert data["new_status"] == "pending"
        
        print(f"✓ Status changed: {data['previous_status']} → {data['new_status']}")
    
    def test_change_status_pending_to_verified(self, client):
        """Test changing status from pending to verified."""
        business_id = _test_state.get('drunken_monkey_id')
        if not business_id:
            pytest.skip("No business_id from registration test")
        
        r = client.post(f"/v1/business/{business_id}/status", json={
            "new_status": "verified",
        })
        
        assert r.status_code == 200
        data = r.json()
        
        assert data["new_status"] == "verified"
        print(f"✓ Status changed to verified")
    
    def test_change_status_verified_to_live(self, client):
        """Test changing status from verified to live."""
        business_id = _test_state.get('drunken_monkey_id')
        if not business_id:
            pytest.skip("No business_id from registration test")
        
        r = client.post(f"/v1/business/{business_id}/status", json={
            "new_status": "live",
        })
        
        assert r.status_code == 200
        data = r.json()
        
        assert data["new_status"] == "live"
        assert "live" in data["message"].lower()
        
        print(f"✓ Business is now LIVE! 🎉")
    
    def test_change_status_invalid_transition(self, client):
        """Test invalid status transition is rejected."""
        business_id = _test_state.get('apollo_clinic_id')
        if not business_id:
            pytest.skip("No apollo_clinic_id from registration test")
        
        # Try to go directly from draft to live (invalid)
        r = client.post(f"/v1/business/{business_id}/status", json={
            "new_status": "live",
        })
        
        assert r.status_code == 400
        assert "invalid" in r.json()["detail"].lower()
        print("✓ Invalid transition rejected")
    
    def test_change_status_not_found(self, client):
        """Test status change for non-existent business."""
        r = client.post("/v1/business/nonexistent_xyz/status", json={
            "new_status": "pending",
        })
        
        assert r.status_code == 404
        print("✓ Status change 404 for non-existent")


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL CONFIGURATION TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestToolConfiguration:
    """Test tool configuration endpoints."""
    
    def test_get_tools_cafe(self, client):
        """Test getting tools for a cafe (food_beverage domain)."""
        business_id = _test_state.get('drunken_monkey_id')
        if not business_id:
            pytest.skip("No business_id from registration test")
        
        r = client.get(f"/v1/business/{business_id}/tools")
        
        assert r.status_code == 200
        data = r.json()
        
        assert data["domain"] == "food_beverage"
        assert data["subdomain"] == "cafe"
        assert len(data["available_tools"]) > 0
        
        # Check for expected tools
        tool_names = [t["name"] for t in data["available_tools"]]
        assert "get_business_info" in tool_names  # Universal
        assert "search_menu" in tool_names  # Domain: food_beverage
        
        print(f"✓ Got {len(data['available_tools'])} tools for cafe")
        print(f"  Tools: {', '.join(tool_names)}")
    
    def test_get_tools_clinic(self, client):
        """Test getting tools for a clinic (healthcare domain)."""
        business_id = _test_state.get('apollo_clinic_id')
        if not business_id:
            pytest.skip("No apollo_clinic_id from registration test")
        
        r = client.get(f"/v1/business/{business_id}/tools")
        
        assert r.status_code == 200
        data = r.json()
        
        assert data["domain"] == "healthcare"
        assert data["subdomain"] == "clinic"
        
        tool_names = [t["name"] for t in data["available_tools"]]
        assert "get_business_info" in tool_names  # Universal
        assert "search_services" in tool_names  # Domain: healthcare
        
        print(f"✓ Got {len(data['available_tools'])} tools for clinic")
    
    def test_disable_tool(self, client):
        """Test disabling a tool."""
        business_id = _test_state.get('drunken_monkey_id')
        if not business_id:
            pytest.skip("No business_id from registration test")
        
        r = client.post(f"/v1/business/{business_id}/tools", json={
            "enable_tools": [],
            "disable_tools": ["wifi_info"],
        })
        
        assert r.status_code == 200
        data = r.json()
        
        assert "wifi_info" in data["disabled_tools"]
        print("✓ Disabled wifi_info tool")
    
    def test_enable_custom_tool(self, client):
        """Test enabling a custom tool."""
        business_id = _test_state.get('drunken_monkey_id')
        if not business_id:
            pytest.skip("No business_id from registration test")
        
        r = client.post(f"/v1/business/{business_id}/tools", json={
            "enable_tools": ["custom_loyalty_program"],
            "disable_tools": [],
        })
        
        assert r.status_code == 200
        data = r.json()
        
        assert "custom_loyalty_program" in data["custom_tools"]
        print("✓ Added custom_loyalty_program tool")
    
    def test_get_tools_not_found(self, client):
        """Test getting tools for non-existent business."""
        r = client.get("/v1/business/nonexistent_xyz/tools")
        
        assert r.status_code == 404
        print("✓ Tools 404 for non-existent")


# ═══════════════════════════════════════════════════════════════════════════════
# DELETE TESTS (Run Last)
# ═══════════════════════════════════════════════════════════════════════════════

class TestDelete:
    """Test business deletion (soft delete)."""
    
    def test_delete_business(self, client):
        """Test soft deleting a business."""
        business_id = _test_state.get('urban_salon_id')
        if not business_id:
            pytest.skip("No urban_salon_id from registration test")
        
        r = client.delete(f"/v1/business/{business_id}")
        
        assert r.status_code == 200
        assert r.json()["deleted"] is True
        
        print(f"✓ Deleted business: {business_id}")
    
    def test_get_deleted_business(self, client):
        """Test that deleted business is not found."""
        business_id = _test_state.get('urban_salon_id')
        if not business_id:
            pytest.skip("No urban_salon_id from registration test")
        
        r = client.get(f"/v1/business/{business_id}")
        
        assert r.status_code == 404
        print("✓ Deleted business returns 404")
    
    def test_delete_not_found(self, client):
        """Test deleting non-existent business."""
        r = client.delete("/v1/business/nonexistent_xyz")
        
        assert r.status_code == 404
        print("✓ Delete 404 for non-existent")


# ═══════════════════════════════════════════════════════════════════════════════
# OPENAPI SCHEMA TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestOpenAPI:
    """Test OpenAPI schema generation."""
    
    def test_openapi_json(self, client):
        """Test OpenAPI JSON schema is available."""
        r = client.get("/openapi.json")
        
        assert r.status_code == 200
        schema = r.json()
        
        assert schema["info"]["title"] == "OmInsights Business Service"
        assert "/v1/business/register" in schema["paths"]
        assert "/v1/business/verify-otp" in schema["paths"]
        
        print(f"✓ OpenAPI schema has {len(schema['paths'])} paths")
    
    def test_swagger_docs(self, client):
        """Test Swagger UI is available."""
        r = client.get("/docs")
        
        assert r.status_code == 200
        print("✓ Swagger UI available at /docs")


# ═══════════════════════════════════════════════════════════════════════════════
# SUMMARY TEST
# ═══════════════════════════════════════════════════════════════════════════════

class TestSummary:
    """Final summary test."""
    
    def test_print_summary(self, client, mongodb):
        """Print test summary with database stats."""
        print("\n" + "="*60)
        print("TEST SUMMARY")
        print("="*60)
        
        # Count documents in test collections
        businesses = mongodb.db['test_businesses'].count_documents({})
        verifications = mongodb.db['test_verifications'].count_documents({})
        phone_mappings = mongodb.db['test_phone_mapping'].count_documents({})
        
        print(f"\nDatabase: test_business_service")
        print(f"  - test_businesses: {businesses} documents")
        print(f"  - test_verifications: {verifications} documents")
        print(f"  - test_phone_mapping: {phone_mappings} documents")
        
        print("\n✅ All integration tests completed!")
        print("="*60 + "\n")
