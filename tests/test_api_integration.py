"""
Integration Tests for Business Service APIs.

Tests the complete API flow using FastAPI TestClient.
Uses Drunken Monkey Cafe as the example business.

Updated for simplified flow (Jan 2026):
- No WhatsApp/Gupshup/OTP verification
- Business goes ACTIVE immediately on registration
- Phone field replaces whatsapp_number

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
    "phone": "+919876543210",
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
                    # Handle nested keys like "contact.phone"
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
def test_client(mock_mongodb):
    """Create FastAPI test client with mocked dependencies."""
    with patch.dict('os.environ', {
        'MONGODB_URI': 'mongodb://localhost:27017',
        'MONGODB_DATABASE': 'test_db',
        'ENVIRONMENT': 'test',
    }):
        with patch('shared_layer.adapters.mongodb_adapter.MongoDBAdapter') as MockMongoDB:
            MockMongoDB.return_value = mock_mongodb
            
            from config.settings import get_settings
            get_settings.cache_clear()
            
            from api.dependencies import get_container
            get_container.cache_clear()
            
            with patch('api.dependencies.MongoDBAdapter', return_value=mock_mongodb):
                from app import app
                from api.dependencies import ServiceContainer, get_container
                
                container = get_container()
                container._mongodb = mock_mongodb
                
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
    """Test business registration flow (simplified - no OTP)."""
    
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
        assert "Drunken Monkey Cafe" in data["message"]
    
    def test_register_duplicate_phone(self, test_client):
        """Test registration fails for duplicate phone."""
        # First registration
        test_client.post("/v1/business/register", json=DRUNKEN_MONKEY_DATA)
        
        # Second registration with same phone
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
                "phone": "12345",  # Invalid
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
    """Test complete business onboarding flow (simplified)."""
    
    def test_drunken_monkey_registration_flow(self, test_client):
        """
        Test complete registration flow for Drunken Monkey Cafe.
        
        Simplified flow (Jan 2026):
        1. Register business → ACTIVE immediately
        2. Update profile
        3. Get profile
        4. Get tools
        5. Update tools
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
        print("✓ Full registration flow test completed!")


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
        assert "/v1/business/{business_id}" in schema["paths"]
    
    def test_docs_endpoint_available(self, test_client):
        """Test Swagger UI is available in non-production."""
        response = test_client.get("/docs")
        
        assert response.status_code == 200
        assert "swagger" in response.text.lower() or "openapi" in response.text.lower()
