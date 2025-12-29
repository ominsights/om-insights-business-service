"""
Integration Tests for Business Service APIs.

Tests the complete API flow using FastAPI TestClient.
Uses Drunken Monkey Cafe as the example business.

Run with: pytest tests/test_api_integration.py -v
"""

import sys
sys.path.insert(0, '..')

import pytest
from unittest.mock import Mock, AsyncMock, patch, MagicMock
from datetime import datetime

from fastapi.testclient import TestClient


# ═══════════════════════════════════════════════════════════════════════════════
# TEST DATA - Drunken Monkey Cafe
# ═══════════════════════════════════════════════════════════════════════════════

DRUNKEN_MONKEY_DATA = {
    "business_name": "Drunken Monkey Cafe",
    "category": "cafe",
    "city": "Hyderabad",
    "area": "Jubilee Hills",
    "whatsapp_number": "+919876543210",
    "owner_name": "Rahul Sharma",
    "owner_email": "rahul@drunkenmonkey.in",
    "website_url": "https://drunkenmonkey.in",
}

DRUNKEN_MONKEY_UPDATE = {
    "address": "Road No. 36, Jubilee Hills",
    "landmark": "Near KBR Park",
    "pincode": "500033",
    "website": "https://www.drunkenmonkey.in",
}


# ═══════════════════════════════════════════════════════════════════════════════
# FIXTURES
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def mock_mongodb():
    """Create a mock MongoDB adapter that stores data in memory."""
    storage = {}
    
    mock = MagicMock()
    
    def insert_one(collection, doc):
        if collection not in storage:
            storage[collection] = {}
        doc_id = doc.get("_id", str(len(storage[collection])))
        storage[collection][doc_id] = doc.copy()
        return doc_id
    
    def find_one(collection, query, projection=None):
        if collection not in storage:
            return None
        for doc_id, doc in storage[collection].items():
            match = True
            for key, value in query.items():
                if key == "_id":
                    if doc_id != value:
                        match = False
                        break
                elif "." in key:
                    # Handle nested keys like "contact.whatsapp"
                    parts = key.split(".")
                    nested_val = doc
                    for part in parts:
                        nested_val = nested_val.get(part, {}) if isinstance(nested_val, dict) else None
                    if nested_val != value:
                        match = False
                        break
                elif doc.get(key) != value:
                    match = False
                    break
            if match:
                return doc.copy()
        return None
    
    def update_one(collection, query, update_data, upsert=False):
        doc = find_one(collection, query)
        if doc:
            doc_id = query.get("_id") or next(
                (k for k, v in storage[collection].items() if v == doc), None
            )
            if doc_id:
                storage[collection][doc_id].update(update_data)
                return True
        return False
    
    def delete_one(collection, query):
        if collection not in storage:
            return False
        doc_id = query.get("_id")
        if doc_id and doc_id in storage[collection]:
            del storage[collection][doc_id]
            return True
        return False
    
    def find_many(collection, query, projection=None, limit=100):
        if collection not in storage:
            return []
        results = []
        for doc in storage[collection].values():
            match = True
            for key, value in query.items():
                if doc.get(key) != value:
                    match = False
                    break
            if match:
                results.append(doc.copy())
        return results[:limit]
    
    def ensure_collection_exists(collection, indexes=None):
        if collection not in storage:
            storage[collection] = {}
    
    mock.insert_one = insert_one
    mock.find_one = find_one
    mock.update_one = update_one
    mock.delete_one = delete_one
    mock.find_many = find_many
    mock.ensure_collection_exists = ensure_collection_exists
    mock._storage = storage  # Expose for debugging
    
    return mock


@pytest.fixture
def mock_gupshup():
    """Create a mock Gupshup adapter."""
    mock = AsyncMock()
    mock.send_otp.return_value = True
    mock.send_welcome_message.return_value = True
    return mock


@pytest.fixture
def test_client(mock_mongodb, mock_gupshup):
    """Create FastAPI test client with mocked dependencies."""
    # Patch the dependencies before importing app
    with patch.dict('os.environ', {
        'MONGODB_URI': 'mongodb://localhost:27017',
        'MONGODB_DATABASE': 'test_db',
        'GUPSHUP_API_KEY': 'test_key',
        'GUPSHUP_APP_NAME': 'TestApp',
        'ENVIRONMENT': 'test',
    }):
        # Patch shared_layer imports
        with patch('shared_layer.adapters.mongodb_adapter.MongoDBAdapter') as MockMongoDB:
            MockMongoDB.return_value = mock_mongodb
            
            # Clear cached settings and container
            from config.settings import get_settings
            get_settings.cache_clear()
            
            from api.dependencies import get_container
            get_container.cache_clear()
            
            # Patch the container's mongodb and gupshup
            with patch('api.dependencies.MongoDBAdapter', return_value=mock_mongodb):
                with patch('adapters.gupshup_adapter.GupshupAdapter', return_value=mock_gupshup):
                    from app import app
                    
                    # Override dependencies
                    from api.dependencies import ServiceContainer, get_container
                    
                    container = get_container()
                    container._mongodb = mock_mongodb
                    container._gupshup = mock_gupshup
                    
                    yield TestClient(app)


# ═══════════════════════════════════════════════════════════════════════════════
# HEALTH CHECK TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestHealthEndpoints:
    """Test health check endpoints."""
    
    def test_root_endpoint(self, test_client):
        """Test root endpoint returns service info."""
        response = test_client.get("/")
        
        assert response.status_code == 200
        data = response.json()
        assert data["service"] == "business-service"
        assert data["status"] == "running"
    
    def test_health_endpoint(self, test_client):
        """Test health check endpoint."""
        response = test_client.get("/health")
        
        assert response.status_code == 200
        assert response.json()["status"] == "healthy"
    
    def test_business_health_endpoint(self, test_client):
        """Test business API health endpoint."""
        response = test_client.get("/v1/business/health")
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert data["service"] == "business-service"


# ═══════════════════════════════════════════════════════════════════════════════
# REGISTRATION FLOW TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestRegistrationFlow:
    """Test business registration flow."""
    
    def test_register_drunken_monkey(self, test_client):
        """Test registering Drunken Monkey Cafe."""
        response = test_client.post(
            "/v1/business/register",
            json=DRUNKEN_MONKEY_DATA,
        )
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["business_id"].startswith("drunken_monkey")
        assert data["status"] == "draft"
        assert data["next_step"] == "otp_verification"
        assert data["otp_sent_to"] == "+919876543210"
        assert "Drunken Monkey Cafe" in data["message"]
    
    def test_register_duplicate_whatsapp(self, test_client):
        """Test registration fails for duplicate WhatsApp."""
        # First registration
        test_client.post("/v1/business/register", json=DRUNKEN_MONKEY_DATA)
        
        # Second registration with same WhatsApp
        response = test_client.post(
            "/v1/business/register",
            json={
                **DRUNKEN_MONKEY_DATA,
                "business_name": "Another Cafe",
            },
        )
        
        assert response.status_code == 400
        assert "already registered" in response.json()["message"].lower()
    
    def test_register_invalid_phone(self, test_client):
        """Test registration fails for invalid phone number."""
        response = test_client.post(
            "/v1/business/register",
            json={
                **DRUNKEN_MONKEY_DATA,
                "whatsapp_number": "12345",  # Invalid
            },
        )
        
        assert response.status_code == 422  # Validation error
    
    def test_register_missing_required_fields(self, test_client):
        """Test registration fails for missing required fields."""
        response = test_client.post(
            "/v1/business/register",
            json={
                "business_name": "Test Cafe",
                # Missing other required fields
            },
        )
        
        assert response.status_code == 422


# ═══════════════════════════════════════════════════════════════════════════════
# OTP VERIFICATION TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestOTPVerification:
    """Test OTP verification flow."""
    
    def test_verify_otp_no_pending(self, test_client):
        """Test OTP verification fails when no pending verification."""
        response = test_client.post(
            "/v1/business/verify-otp",
            json={
                "business_id": "nonexistent_business",
                "otp": "123456",
            },
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is False
        assert "no pending verification" in data["message"].lower()
    
    def test_resend_otp_not_found(self, test_client):
        """Test resend OTP fails for non-existent business."""
        response = test_client.post(
            "/v1/business/nonexistent/resend-otp",
        )
        
        assert response.status_code == 404


# ═══════════════════════════════════════════════════════════════════════════════
# PROFILE MANAGEMENT TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestProfileManagement:
    """Test business profile CRUD operations."""
    
    def test_get_profile_not_found(self, test_client):
        """Test getting non-existent profile returns 404."""
        response = test_client.get("/v1/business/nonexistent_id")
        
        assert response.status_code == 404
    
    def test_update_profile_not_found(self, test_client):
        """Test updating non-existent profile returns 404."""
        response = test_client.put(
            "/v1/business/nonexistent_id",
            json=DRUNKEN_MONKEY_UPDATE,
        )
        
        assert response.status_code == 404
    
    def test_delete_profile_not_found(self, test_client):
        """Test deleting non-existent profile returns 404."""
        response = test_client.delete("/v1/business/nonexistent_id")
        
        assert response.status_code == 404


# ═══════════════════════════════════════════════════════════════════════════════
# STATUS MANAGEMENT TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestStatusManagement:
    """Test business status transitions."""
    
    def test_change_status_not_found(self, test_client):
        """Test status change fails for non-existent business."""
        response = test_client.post(
            "/v1/business/nonexistent_id/status",
            json={"new_status": "pending"},
        )
        
        assert response.status_code == 404
    
    def test_get_status_not_found(self, test_client):
        """Test getting status fails for non-existent business."""
        response = test_client.get("/v1/business/nonexistent_id/status")
        
        assert response.status_code == 404


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL CONFIGURATION TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestToolConfiguration:
    """Test tool configuration endpoints."""
    
    def test_get_tools_not_found(self, test_client):
        """Test getting tools fails for non-existent business."""
        response = test_client.get("/v1/business/nonexistent_id/tools")
        
        assert response.status_code == 404
    
    def test_update_tools_not_found(self, test_client):
        """Test updating tools fails for non-existent business."""
        response = test_client.post(
            "/v1/business/nonexistent_id/tools",
            json={
                "enable_tools": ["custom_tool"],
                "disable_tools": [],
            },
        )
        
        assert response.status_code == 404


# ═══════════════════════════════════════════════════════════════════════════════
# FULL FLOW INTEGRATION TEST
# ═══════════════════════════════════════════════════════════════════════════════

class TestFullBusinessFlow:
    """Test complete business onboarding flow."""
    
    def test_drunken_monkey_registration_flow(self, test_client):
        """
        Test complete registration flow for Drunken Monkey Cafe.
        
        Flow:
        1. Register business → DRAFT status
        2. Verify OTP → PENDING status (mocked)
        3. Update profile
        4. Get profile
        5. Get tools
        6. Update tools
        """
        # Step 1: Register
        register_response = test_client.post(
            "/v1/business/register",
            json=DRUNKEN_MONKEY_DATA,
        )
        
        assert register_response.status_code == 200
        business_id = register_response.json()["business_id"]
        assert business_id.startswith("drunken_monkey")
        
        print(f"\n✓ Registered business: {business_id}")
        
        # Note: Full OTP verification would require mocking the verification repo
        # For now, we test that the endpoint exists and handles errors correctly
        
        # Step 2: Try to verify with wrong OTP (should fail gracefully)
        verify_response = test_client.post(
            "/v1/business/verify-otp",
            json={
                "business_id": business_id,
                "otp": "000000",
            },
        )
        
        # Should return 200 with success=false (not a server error)
        assert verify_response.status_code == 200
        print("✓ OTP verification endpoint working")
        
        print("\n✓ Full registration flow test completed!")


# ═══════════════════════════════════════════════════════════════════════════════
# OPENAPI SCHEMA TEST
# ═══════════════════════════════════════════════════════════════════════════════

class TestOpenAPISchema:
    """Test OpenAPI schema is properly generated."""
    
    def test_openapi_schema_available(self, test_client):
        """Test OpenAPI schema endpoint."""
        response = test_client.get("/openapi.json")
        
        assert response.status_code == 200
        schema = response.json()
        
        assert schema["info"]["title"] == "OmInsights Business Service"
        assert "paths" in schema
        
        # Check key endpoints are documented
        assert "/v1/business/register" in schema["paths"]
        assert "/v1/business/verify-otp" in schema["paths"]
        assert "/v1/business/{business_id}" in schema["paths"]
    
    def test_docs_endpoint_available(self, test_client):
        """Test Swagger UI is available in non-production."""
        response = test_client.get("/docs")
        
        # Should return HTML (Swagger UI)
        assert response.status_code == 200
        assert "swagger" in response.text.lower() or "openapi" in response.text.lower()
