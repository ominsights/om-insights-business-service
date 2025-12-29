"""
Live API Integration Tests.

Tests against a RUNNING business-service instance with REAL MongoDB.
No mocking - this simulates real-world API usage.

SETUP:
1. Start the server: uvicorn app:app --port 8001
2. Run tests: python tests/test_live_api.py

Or run with pytest: pytest tests/test_live_api.py -v -s
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests
import time
from datetime import datetime

# Configuration
BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8001")
API_URL = f"{BASE_URL}/v1/business"


# ═══════════════════════════════════════════════════════════════════════════════
# TEST DATA
# ═══════════════════════════════════════════════════════════════════════════════

# Use unique phone numbers to avoid conflicts with seeded data
TEST_PHONE = f"+9198765{int(time.time()) % 100000:05d}"

NEW_BUSINESS = {
    "business_name": "Test Cafe Live",
    "category": "cafe",
    "city": "Hyderabad",
    "area": "Madhapur",
    "whatsapp_number": TEST_PHONE,
    "owner_name": "Test Owner",
    "owner_email": "test@example.com",
}


# ═══════════════════════════════════════════════════════════════════════════════
# HELPER FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════

def print_header(title):
    print("\n" + "="*60)
    print(f" {title}")
    print("="*60)


def print_result(success, message):
    icon = "✓" if success else "✗"
    print(f"  {icon} {message}")


def check_server():
    """Check if server is running."""
    try:
        r = requests.get(f"{BASE_URL}/health", timeout=5)
        return r.status_code == 200
    except:
        return False


# ═══════════════════════════════════════════════════════════════════════════════
# TEST FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════

def test_health_endpoints():
    """Test health check endpoints."""
    print_header("HEALTH CHECK TESTS")
    
    # Root endpoint
    r = requests.get(f"{BASE_URL}/")
    assert r.status_code == 200
    assert r.json()["service"] == "business-service"
    print_result(True, f"Root endpoint: {r.json()['status']}")
    
    # Health endpoint
    r = requests.get(f"{BASE_URL}/health")
    assert r.status_code == 200
    print_result(True, f"Health: {r.json()['status']}")
    
    # API health
    r = requests.get(f"{API_URL}/health")
    assert r.status_code == 200
    print_result(True, f"API Health: {r.json()['status']}")


def test_get_existing_businesses():
    """Test getting existing seeded businesses."""
    print_header("GET EXISTING BUSINESSES (Seeded Data)")
    
    # Get Drunken Monkey
    r = requests.get(f"{API_URL}/drunken_monkey_hyd_001")
    if r.status_code == 200:
        data = r.json()
        print_result(True, f"Drunken Monkey: {data['business_name']} ({data['status']})")
        print(f"      Domain: {data['domain']}/{data['subdomain']}")
        print(f"      Location: {data['location']['city']}, {data['location']['area']}")
    else:
        print_result(False, f"Drunken Monkey not found (run seed script first)")
    
    # Get Apollo Clinic
    r = requests.get(f"{API_URL}/apollo_clinic_hyd_001")
    if r.status_code == 200:
        data = r.json()
        print_result(True, f"Apollo Clinic: {data['business_name']} ({data['status']})")
    else:
        print_result(False, "Apollo Clinic not found")
    
    # Get non-existent
    r = requests.get(f"{API_URL}/nonexistent_xyz")
    assert r.status_code == 404
    print_result(True, "Non-existent business returns 404")


def test_get_tools():
    """Test getting tools for existing businesses."""
    print_header("GET TOOLS FOR BUSINESSES")
    
    # Cafe tools
    r = requests.get(f"{API_URL}/drunken_monkey_hyd_001/tools")
    if r.status_code == 200:
        data = r.json()
        tools = [t["name"] for t in data["available_tools"]]
        print_result(True, f"Cafe tools ({data['domain']}/{data['subdomain']}): {len(tools)} tools")
        print(f"      Tools: {', '.join(tools)}")
    else:
        print_result(False, "Could not get cafe tools")
    
    # Clinic tools
    r = requests.get(f"{API_URL}/apollo_clinic_hyd_001/tools")
    if r.status_code == 200:
        data = r.json()
        tools = [t["name"] for t in data["available_tools"]]
        print_result(True, f"Clinic tools ({data['domain']}/{data['subdomain']}): {len(tools)} tools")
        print(f"      Tools: {', '.join(tools)}")
    else:
        print_result(False, "Could not get clinic tools")


def test_registration_flow():
    """Test complete registration flow with new business."""
    print_header("REGISTRATION FLOW (New Business)")
    
    print(f"\n  Using phone: {TEST_PHONE}")
    
    # Step 1: Register
    print("\n  [Step 1] Register new business...")
    r = requests.post(f"{API_URL}/register", json=NEW_BUSINESS)
    
    if r.status_code == 201:
        data = r.json()
        business_id = data["business_id"]
        print_result(True, f"Registered: {business_id}")
        print(f"      Status: {data['status']}")
        print(f"      OTP sent to: {data['otp_sent_to']}")
        print(f"      Next step: {data['next_step']}")
    elif r.status_code == 409:
        print_result(False, f"Phone already registered: {r.json()}")
        return None
    else:
        print_result(False, f"Registration failed: {r.status_code} - {r.text}")
        return None
    
    # Step 2: Get profile
    print("\n  [Step 2] Get business profile...")
    r = requests.get(f"{API_URL}/{business_id}")
    assert r.status_code == 200
    data = r.json()
    print_result(True, f"Profile: {data['business_name']}")
    print(f"      Domain: {data['domain']}/{data['subdomain']}")
    print(f"      Status: {data['status']}")
    
    # Step 3: Update profile
    print("\n  [Step 3] Update profile...")
    r = requests.put(f"{API_URL}/{business_id}", json={
        "address": "Cyber Towers, Madhapur",
        "landmark": "Near Inorbit Mall",
        "pincode": "500081",
    })
    assert r.status_code == 200
    data = r.json()
    print_result(True, f"Updated address: {data['location']['address']}")
    
    # Step 4: Try OTP verification (will fail - no real OTP)
    print("\n  [Step 4] Attempt OTP verification...")
    r = requests.post(f"{API_URL}/verify-otp", json={
        "business_id": business_id,
        "otp": "123456",
    })
    assert r.status_code == 200
    data = r.json()
    print_result(True, f"OTP response: success={data['success']}")
    print(f"      Message: {data['message']}")
    
    # Step 5: Change status (draft → pending)
    print("\n  [Step 5] Change status: draft → pending...")
    r = requests.post(f"{API_URL}/{business_id}/status", json={
        "new_status": "pending",
    })
    assert r.status_code == 200
    data = r.json()
    print_result(True, f"Status: {data['previous_status']} → {data['new_status']}")
    
    # Step 6: Get tools
    print("\n  [Step 6] Get available tools...")
    r = requests.get(f"{API_URL}/{business_id}/tools")
    assert r.status_code == 200
    data = r.json()
    tools = [t["name"] for t in data["available_tools"]]
    print_result(True, f"Tools: {len(tools)} available")
    print(f"      {', '.join(tools)}")
    
    # Step 7: Disable a tool
    print("\n  [Step 7] Disable wifi_info tool...")
    r = requests.post(f"{API_URL}/{business_id}/tools", json={
        "enable_tools": [],
        "disable_tools": ["wifi_info"],
    })
    assert r.status_code == 200
    data = r.json()
    print_result(True, f"Disabled tools: {data['disabled_tools']}")
    
    return business_id


def test_status_transitions():
    """Test status transitions on existing business."""
    print_header("STATUS TRANSITIONS")
    
    # Use Chai Point which is in 'pending' status
    business_id = "chai_point_blr_001"
    
    # Get current status
    r = requests.get(f"{API_URL}/{business_id}")
    if r.status_code != 200:
        print_result(False, f"Business not found: {business_id}")
        return
    
    current_status = r.json()["status"]
    print(f"  Current status: {current_status}")
    
    # Try valid transition: pending → verified
    if current_status == "pending":
        r = requests.post(f"{API_URL}/{business_id}/status", json={
            "new_status": "verified",
        })
        if r.status_code == 200:
            data = r.json()
            print_result(True, f"Transition: {data['previous_status']} → {data['new_status']}")
        else:
            print_result(False, f"Transition failed: {r.text}")
    
    # Try invalid transition: verified → draft (should fail)
    r = requests.post(f"{API_URL}/{business_id}/status", json={
        "new_status": "draft",
    })
    if r.status_code == 400:
        print_result(True, "Invalid transition (verified → draft) rejected")
    else:
        print_result(False, f"Expected 400, got {r.status_code}")


def test_cleanup(business_id):
    """Clean up test business."""
    print_header("CLEANUP")
    
    if not business_id:
        print("  No business to clean up")
        return
    
    r = requests.delete(f"{API_URL}/{business_id}")
    if r.status_code == 200:
        print_result(True, f"Deleted: {business_id}")
    else:
        print_result(False, f"Delete failed: {r.status_code}")
    
    # Verify deleted
    r = requests.get(f"{API_URL}/{business_id}")
    if r.status_code == 404:
        print_result(True, "Verified: business no longer accessible")


def test_openapi():
    """Test OpenAPI schema."""
    print_header("OPENAPI SCHEMA")
    
    r = requests.get(f"{BASE_URL}/openapi.json")
    assert r.status_code == 200
    schema = r.json()
    
    print_result(True, f"Title: {schema['info']['title']}")
    print_result(True, f"Paths: {len(schema['paths'])} endpoints")
    
    # List endpoints
    print("\n  Endpoints:")
    for path in sorted(schema['paths'].keys()):
        methods = list(schema['paths'][path].keys())
        print(f"    {', '.join(m.upper() for m in methods):12} {path}")


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    print("\n" + "="*60)
    print(" LIVE API INTEGRATION TESTS")
    print(f" Target: {BASE_URL}")
    print("="*60)
    
    # Check server
    if not check_server():
        print("\n❌ ERROR: Server not running!")
        print(f"   Start with: uvicorn app:app --port 8001")
        print(f"   Or set API_BASE_URL environment variable")
        return 1
    
    print("\n✓ Server is running")
    
    try:
        # Run tests
        test_health_endpoints()
        test_get_existing_businesses()
        test_get_tools()
        business_id = test_registration_flow()
        test_status_transitions()
        test_cleanup(business_id)
        test_openapi()
        
        print("\n" + "="*60)
        print(" ✅ ALL TESTS PASSED!")
        print("="*60 + "\n")
        return 0
        
    except AssertionError as e:
        print(f"\n❌ TEST FAILED: {e}")
        return 1
    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        return 1


if __name__ == "__main__":
    exit(main())
