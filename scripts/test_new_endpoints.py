#!/usr/bin/env python3
"""
Test script for new admin portal endpoints.

Tests the 3 critical endpoints:
1. GET /v1/business - List businesses
2. GET /v1/business/stats - Business statistics
3. GET /v1/business/lookup/phone/{phone} - Phone lookup
"""

import requests
import json
from typing import Dict, Any

BASE_URL = "http://localhost:8005"


def print_response(title: str, response: requests.Response):
    """Pretty print API response."""
    print(f"\n{'='*80}")
    print(f"  {title}")
    print(f"{'='*80}")
    print(f"Status Code: {response.status_code}")
    print(f"\nResponse:")
    print(json.dumps(response.json(), indent=2))


def test_list_businesses():
    """Test business list endpoint."""
    print("\n\n🧪 Testing Business List Endpoint")
    print("="*80)
    
    # Test 1: Get all businesses (first page)
    response = requests.get(f"{BASE_URL}/v1/business?page=1&page_size=5")
    print_response("Test 1: List all businesses (page 1, 5 items)", response)
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert "total" in data
    assert "page" in data
    assert "page_size" in data
    assert "total_pages" in data
    
    # Test 2: Filter by status
    response = requests.get(f"{BASE_URL}/v1/business?status=live")
    print_response("Test 2: Filter by status=live", response)
    assert response.status_code == 200
    data = response.json()
    for item in data["items"]:
        assert item["status"] == "live"
    
    # Test 3: Search by name
    response = requests.get(f"{BASE_URL}/v1/business?search=cafe")
    print_response("Test 3: Search for 'cafe'", response)
    assert response.status_code == 200
    data = response.json()
    for item in data["items"]:
        assert "cafe" in item["business_name"].lower() or "cafe" in item["business_id"].lower()
    
    # Test 4: Filter by city
    response = requests.get(f"{BASE_URL}/v1/business?city=Hyderabad")
    print_response("Test 4: Filter by city=Hyderabad", response)
    assert response.status_code == 200
    
    # Test 5: Multiple filters
    response = requests.get(f"{BASE_URL}/v1/business?status=live&domain=food_beverage")
    print_response("Test 5: Multiple filters (status=live, domain=food_beverage)", response)
    assert response.status_code == 200
    
    print("\n✅ All list endpoint tests passed!")


def test_statistics():
    """Test statistics endpoint."""
    print("\n\n🧪 Testing Statistics Endpoint")
    print("="*80)
    
    response = requests.get(f"{BASE_URL}/v1/business/stats")
    print_response("Business Statistics", response)
    
    assert response.status_code == 200
    data = response.json()
    
    # Verify structure
    assert "total_businesses" in data
    assert "by_status" in data
    assert "by_domain" in data
    assert "recent_registrations" in data
    
    # Verify by_status has all status types
    assert "draft" in data["by_status"]
    assert "pending" in data["by_status"]
    assert "verified" in data["by_status"]
    assert "live" in data["by_status"]
    assert "suspended" in data["by_status"]
    
    # Verify recent_registrations structure
    assert "today" in data["recent_registrations"]
    assert "this_week" in data["recent_registrations"]
    assert "this_month" in data["recent_registrations"]
    
    print("\n✅ Statistics endpoint test passed!")


def test_phone_lookup():
    """Test phone lookup endpoint."""
    print("\n\n🧪 Testing Phone Lookup Endpoint")
    print("="*80)
    
    # Test 1: Lookup existing phone
    phone = "+919876543210"  # Drunken Monkey Cafe
    response = requests.get(f"{BASE_URL}/v1/business/lookup/phone/{phone}")
    print_response(f"Test 1: Lookup existing phone {phone}", response)
    
    assert response.status_code == 200
    data = response.json()
    assert data["found"] == True
    assert data["business_id"] is not None
    assert data["business_name"] is not None
    assert data["status"] is not None
    
    # Test 2: Lookup non-existing phone
    phone = "+919999999999"
    response = requests.get(f"{BASE_URL}/v1/business/lookup/phone/{phone}")
    print_response(f"Test 2: Lookup non-existing phone {phone}", response)
    
    assert response.status_code == 200
    data = response.json()
    assert data["found"] == False
    assert data["business_id"] is None
    assert data["business_name"] is None
    
    print("\n✅ Phone lookup endpoint tests passed!")


def test_health():
    """Test health endpoint."""
    print("\n\n🧪 Testing Health Endpoint")
    print("="*80)
    
    response = requests.get(f"{BASE_URL}/v1/business/health")
    print_response("Health Check", response)
    
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["service"] == "business-service"
    
    print("\n✅ Health endpoint test passed!")


def main():
    """Run all tests."""
    print("\n" + "="*80)
    print("  🚀 Testing New Admin Portal Endpoints")
    print("="*80)
    
    try:
        # Test health first to ensure service is running
        test_health()
        
        # Test the 3 critical endpoints
        test_list_businesses()
        test_statistics()
        test_phone_lookup()
        
        print("\n\n" + "="*80)
        print("  ✅ ALL TESTS PASSED!")
        print("="*80)
        print("\n🎉 All 3 critical endpoints are working correctly!")
        print("\nThe admin portal now has:")
        print("  1. ✅ Business list with pagination and filters")
        print("  2. ✅ Dashboard statistics")
        print("  3. ✅ Phone number lookup")
        print("\n")
        
    except AssertionError as e:
        print(f"\n\n❌ TEST FAILED: {e}")
        return 1
    except requests.exceptions.ConnectionError:
        print(f"\n\n❌ ERROR: Could not connect to {BASE_URL}")
        print("Make sure the service is running on port 8005")
        return 1
    except Exception as e:
        print(f"\n\n❌ UNEXPECTED ERROR: {e}")
        return 1
    
    return 0


if __name__ == "__main__":
    exit(main())
