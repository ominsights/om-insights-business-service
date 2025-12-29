"""
Simple API Integration Tests for Business Service.

These tests use minimal mocking and test the API contract.
Run with: pytest tests/test_api_simple.py -v

For full integration tests with real MongoDB, set:
  MONGODB_URI=mongodb://localhost:27017
  MONGODB_DATABASE=test_business_service
"""

import sys
sys.path.insert(0, '..')

import os
import pytest
from datetime import datetime
from unittest.mock import patch, MagicMock, AsyncMock

# Set test environment before imports
os.environ.setdefault('MONGODB_URI', 'mongodb://localhost:27017')
os.environ.setdefault('MONGODB_DATABASE', 'test_db')
os.environ.setdefault('GUPSHUP_API_KEY', 'test_key')
os.environ.setdefault('GUPSHUP_APP_NAME', 'TestApp')
os.environ.setdefault('ENVIRONMENT', 'test')


# ═══════════════════════════════════════════════════════════════════════════════
# TEST DATA - Drunken Monkey Cafe
# ═══════════════════════════════════════════════════════════════════════════════

DRUNKEN_MONKEY = {
    "business_name": "Drunken Monkey Cafe",
    "category": "cafe",
    "city": "Hyderabad",
    "area": "Jubilee Hills",
    "whatsapp_number": "+919876543210",
    "owner_name": "Rahul Sharma",
    "owner_email": "rahul@drunkenmonkey.in",
    "website_url": "https://drunkenmonkey.in",
}

APOLLO_CLINIC = {
    "business_name": "Apollo Clinic",
    "category": "clinic",
    "city": "Hyderabad",
    "area": "Banjara Hills",
    "whatsapp_number": "+919876543211",
    "owner_name": "Dr. Priya Patel",
    "owner_email": "priya@apolloclinic.in",
}

URBAN_SALON = {
    "business_name": "Urban Salon & Spa",
    "category": "salon",
    "city": "Mumbai",
    "area": "Bandra West",
    "whatsapp_number": "+919876543212",
    "owner_name": "Amit Kumar",
}


# ═══════════════════════════════════════════════════════════════════════════════
# IN-MEMORY STORAGE FOR TESTING
# ═══════════════════════════════════════════════════════════════════════════════

class InMemoryStorage:
    """Simple in-memory storage for testing."""
    
    def __init__(self):
        self.collections = {}
    
    def clear(self):
        self.collections = {}
    
    def get_collection(self, name):
        if name not in self.collections:
            self.collections[name] = {}
        return self.collections[name]


# Global test storage
_test_storage = InMemoryStorage()


def create_mock_mongodb():
    """Create a mock MongoDB adapter with in-memory storage."""
    mock = MagicMock()
    
    def insert_one(collection, doc):
        coll = _test_storage.get_collection(collection)
        doc_id = doc.get("_id", f"doc_{len(coll)}")
        coll[doc_id] = doc.copy()
        return doc_id
    
    def find_one(collection, query, projection=None):
        coll = _test_storage.get_collection(collection)
        for doc_id, doc in coll.items():
            if _matches_query(doc, query, doc_id):
                return doc.copy()
        return None
    
    def update_one(collection, query, update_data, upsert=False):
        coll = _test_storage.get_collection(collection)
        for doc_id, doc in coll.items():
            if _matches_query(doc, query, doc_id):
                doc.update(update_data)
                return True
        return False
    
    def delete_one(collection, query):
        coll = _test_storage.get_collection(collection)
        to_delete = None
        for doc_id, doc in coll.items():
            if _matches_query(doc, query, doc_id):
                to_delete = doc_id
                break
        if to_delete:
            del coll[to_delete]
            return True
        return False
    
    def find_many(collection, query, projection=None, limit=100):
        coll = _test_storage.get_collection(collection)
        results = []
        for doc_id, doc in coll.items():
            if _matches_query(doc, query, doc_id):
                results.append(doc.copy())
        return results[:limit]
    
    def ensure_collection_exists(collection, indexes=None):
        _test_storage.get_collection(collection)
    
    mock.insert_one = insert_one
    mock.find_one = find_one
    mock.update_one = update_one
    mock.delete_one = delete_one
    mock.find_many = find_many
    mock.ensure_collection_exists = ensure_collection_exists
    
    return mock


def _matches_query(doc, query, doc_id):
    """Check if document matches query."""
    for key, value in query.items():
        if key == "_id":
            if doc_id != value and doc.get("_id") != value:
                return False
        elif "." in key:
            # Handle nested keys like "contact.whatsapp"
            parts = key.split(".")
            nested_val = doc
            for part in parts:
                if isinstance(nested_val, dict):
                    nested_val = nested_val.get(part)
                else:
                    nested_val = None
                    break
            if nested_val != value:
                return False
        elif doc.get(key) != value:
            return False
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# FIXTURES
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def clear_storage():
    """Clear storage before each test."""
    _test_storage.clear()
    yield
    _test_storage.clear()


@pytest.fixture
def mock_mongodb():
    """Create mock MongoDB."""
    return create_mock_mongodb()


@pytest.fixture
def mock_gupshup():
    """Create mock Gupshup adapter."""
    mock = AsyncMock()
    mock.send_otp.return_value = True
    mock.send_welcome_message.return_value = True
    return mock


@pytest.fixture
def client(mock_mongodb, mock_gupshup):
    """Create test client with mocked dependencies."""
    from fastapi.testclient import TestClient
    
    # Clear caches
    from config.settings import get_settings
    get_settings.cache_clear()
    
    from api.dependencies import get_container
    get_container.cache_clear()
    
    # Patch MongoDB adapter
    with patch('api.dependencies.MongoDBAdapter', return_value=mock_mongodb):
        with patch('adapters.gupshup_adapter.httpx.AsyncClient'):
            from app import app
            from api.dependencies import get_container
            
            # Inject mocks
            container = get_container()
            container._mongodb = mock_mongodb
            container._gupshup = mock_gupshup
            
            yield TestClient(app)


# ═══════════════════════════════════════════════════════════════════════════════
# TESTS
# ═══════════════════════════════════════════════════════════════════════════════

class TestHealthCheck:
    """Health check tests."""
    
    def test_root(self, client):
        """Test root endpoint."""
        r = client.get("/")
        assert r.status_code == 200
        assert r.json()["service"] == "business-service"
    
    def test_health(self, client):
        """Test health endpoint."""
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "healthy"
    
    def test_api_health(self, client):
        """Test API health endpoint."""
        r = client.get("/v1/business/health")
        assert r.status_code == 200


class TestRegistration:
    """Registration endpoint tests."""
    
    def test_register_drunken_monkey(self, client):
        """Test registering Drunken Monkey Cafe."""
        r = client.post("/v1/business/register", json=DRUNKEN_MONKEY)
        
        assert r.status_code == 200
        data = r.json()
        
        assert "drunken_monkey" in data["business_id"]
        assert data["status"] == "draft"
        assert data["next_step"] == "otp_verification"
        assert data["otp_sent_to"] == "+919876543210"
    
    def test_register_apollo_clinic(self, client):
        """Test registering Apollo Clinic (healthcare domain)."""
        r = client.post("/v1/business/register", json=APOLLO_CLINIC)
        
        assert r.status_code == 200
        data = r.json()
        
        assert "apollo_clinic" in data["business_id"]
        assert data["status"] == "draft"
    
    def test_register_urban_salon(self, client):
        """Test registering Urban Salon (services domain)."""
        r = client.post("/v1/business/register", json=URBAN_SALON)
        
        assert r.status_code == 200
        data = r.json()
        
        assert "urban_salon" in data["business_id"]
    
    def test_register_duplicate_phone(self, client):
        """Test duplicate phone number is rejected."""
        # First registration
        client.post("/v1/business/register", json=DRUNKEN_MONKEY)
        
        # Second with same phone
        r = client.post("/v1/business/register", json={
            **DRUNKEN_MONKEY,
            "business_name": "Another Cafe",
        })
        
        assert r.status_code == 400
        assert "already registered" in r.json()["message"].lower()
    
    def test_register_phone_normalization(self, client):
        """Test phone number normalization."""
        r = client.post("/v1/business/register", json={
            **DRUNKEN_MONKEY,
            "whatsapp_number": "9876543213",  # Without +91
        })
        
        assert r.status_code == 200
        assert r.json()["otp_sent_to"] == "+919876543213"
    
    def test_register_invalid_phone(self, client):
        """Test invalid phone number is rejected."""
        r = client.post("/v1/business/register", json={
            **DRUNKEN_MONKEY,
            "whatsapp_number": "123",
        })
        
        assert r.status_code == 422
    
    def test_register_missing_fields(self, client):
        """Test missing required fields."""
        r = client.post("/v1/business/register", json={
            "business_name": "Test",
        })
        
        assert r.status_code == 422


class TestOTPVerification:
    """OTP verification tests."""
    
    def test_verify_no_pending(self, client):
        """Test verification fails when no pending OTP."""
        r = client.post("/v1/business/verify-otp", json={
            "business_id": "nonexistent",
            "otp": "123456",
        })
        
        assert r.status_code == 200
        assert r.json()["success"] is False
    
    def test_resend_otp_not_found(self, client):
        """Test resend OTP for non-existent business."""
        r = client.post("/v1/business/nonexistent/resend-otp")
        
        assert r.status_code == 404


class TestProfile:
    """Profile management tests."""
    
    def test_get_not_found(self, client):
        """Test get profile returns 404 for non-existent."""
        r = client.get("/v1/business/nonexistent")
        assert r.status_code == 404
    
    def test_update_not_found(self, client):
        """Test update profile returns 404 for non-existent."""
        r = client.put("/v1/business/nonexistent", json={"business_name": "New Name"})
        assert r.status_code == 404
    
    def test_delete_not_found(self, client):
        """Test delete profile returns 404 for non-existent."""
        r = client.delete("/v1/business/nonexistent")
        assert r.status_code == 404


class TestStatus:
    """Status management tests."""
    
    def test_get_status_not_found(self, client):
        """Test get status returns 404 for non-existent."""
        r = client.get("/v1/business/nonexistent/status")
        assert r.status_code == 404
    
    def test_change_status_not_found(self, client):
        """Test change status returns 404 for non-existent."""
        r = client.post("/v1/business/nonexistent/status", json={"new_status": "pending"})
        assert r.status_code == 404


class TestTools:
    """Tool configuration tests."""
    
    def test_get_tools_not_found(self, client):
        """Test get tools returns 404 for non-existent."""
        r = client.get("/v1/business/nonexistent/tools")
        assert r.status_code == 404
    
    def test_update_tools_not_found(self, client):
        """Test update tools returns 404 for non-existent."""
        r = client.post("/v1/business/nonexistent/tools", json={
            "enable_tools": ["test"],
            "disable_tools": [],
        })
        assert r.status_code == 404


class TestOpenAPI:
    """OpenAPI schema tests."""
    
    def test_openapi_json(self, client):
        """Test OpenAPI JSON is available."""
        r = client.get("/openapi.json")
        
        assert r.status_code == 200
        schema = r.json()
        
        assert schema["info"]["title"] == "OmInsights Business Service"
        assert "/v1/business/register" in schema["paths"]
    
    def test_docs_available(self, client):
        """Test Swagger docs are available."""
        r = client.get("/docs")
        assert r.status_code == 200


# ═══════════════════════════════════════════════════════════════════════════════
# FULL FLOW TEST
# ═══════════════════════════════════════════════════════════════════════════════

class TestFullFlow:
    """End-to-end flow test."""
    
    def test_drunken_monkey_onboarding(self, client):
        """
        Test complete Drunken Monkey onboarding flow.
        
        1. Register → DRAFT
        2. Attempt OTP verification
        3. Check endpoints respond correctly
        """
        print("\n" + "="*60)
        print("DRUNKEN MONKEY CAFE - ONBOARDING FLOW TEST")
        print("="*60)
        
        # Step 1: Register
        print("\n[1] Registering business...")
        r = client.post("/v1/business/register", json=DRUNKEN_MONKEY)
        assert r.status_code == 200
        
        data = r.json()
        business_id = data["business_id"]
        
        print(f"    ✓ Business ID: {business_id}")
        print(f"    ✓ Status: {data['status']}")
        print(f"    ✓ OTP sent to: {data['otp_sent_to']}")
        
        # Step 2: Attempt OTP verification (will fail - no real OTP)
        print("\n[2] Attempting OTP verification...")
        r = client.post("/v1/business/verify-otp", json={
            "business_id": business_id,
            "otp": "123456",
        })
        assert r.status_code == 200
        print(f"    ✓ Verification endpoint working")
        print(f"    ✓ Response: {r.json()['message'][:50]}...")
        
        # Step 3: Check health
        print("\n[3] Checking service health...")
        r = client.get("/v1/business/health")
        assert r.status_code == 200
        print(f"    ✓ Service healthy")
        
        print("\n" + "="*60)
        print("✓ ALL TESTS PASSED")
        print("="*60 + "\n")
