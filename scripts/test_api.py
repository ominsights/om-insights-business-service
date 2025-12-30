#!/usr/bin/env python3
"""
Test Business Service API - Real Calls

Run the server first: python app.py
Then run this: python scripts/test_api.py
"""

import httpx
import json
from datetime import datetime

BASE_URL = "http://localhost:8001"

def print_response(name: str, response: httpx.Response):
    """Pretty print API response."""
    print(f"\n{'='*60}")
    print(f"📍 {name}")
    print(f"{'='*60}")
    print(f"Status: {response.status_code}")
    try:
        data = response.json()
        print(json.dumps(data, indent=2, default=str))
    except:
        print(response.text)

def main():
    client = httpx.Client(base_url=BASE_URL, timeout=30.0)
    
    print("\n" + "🚀 BUSINESS SERVICE API TEST".center(60))
    print("="*60)
    
    # 1. Health Check
    r = client.get("/health")
    print_response("Health Check", r)
    
    # 2. API Health
    r = client.get("/v1/business/health")
    print_response("API Health", r)
    
    # 3. Register a new business
    test_phone = f"+9199999{datetime.now().strftime('%H%M%S')}"  # Unique phone
    register_data = {
        "business_name": "Test Cafe API",
        "category": "cafe",
        "city": "Mumbai",
        "area": "Bandra",
        "whatsapp_number": test_phone,
        "owner_name": "Test Owner",
        "owner_email": "test@example.com",
        "website_url": "https://testcafe.com"
    }
    r = client.post("/v1/business/register", json=register_data)
    print_response("Register Business", r)
    
    business_id = None
    if r.status_code == 201:
        business_id = r.json().get("business_id")
        print(f"\n✅ Created business_id: {business_id}")
    
    # 4. Get existing business (Drunken Monkey from seed data)
    r = client.get("/v1/business/drunken_monkey_hyd_001")
    print_response("Get Business (Drunken Monkey)", r)
    
    # 5. Get tools for a business
    r = client.get("/v1/business/drunken_monkey_hyd_001/tools")
    print_response("Get Tools", r)
    
    # 6. Update business profile
    if business_id:
        update_data = {
            "address": "123 Test Street",
            "landmark": "Near Test Mall",
            "pincode": "400001"
        }
        r = client.put(f"/v1/business/{business_id}", json=update_data)
        print_response("Update Business", r)
    
    # 7. Try to verify OTP (will fail without real OTP, but shows the flow)
    if business_id:
        r = client.post("/v1/business/verify-otp", json={
            "business_id": business_id,
            "otp": "123456"  # Fake OTP - will fail
        })
        print_response("Verify OTP (expected to fail)", r)
    
    # 8. Get the newly created business
    if business_id:
        r = client.get(f"/v1/business/{business_id}")
        print_response("Get Created Business", r)
    
    # 9. Delete the test business (cleanup)
    if business_id:
        r = client.delete(f"/v1/business/{business_id}")
        print_response("Delete Business (cleanup)", r)
    
    # 10. Try to get deleted business (should 404)
    if business_id:
        r = client.get(f"/v1/business/{business_id}")
        print_response("Get Deleted Business (should 404)", r)
    
    print("\n" + "="*60)
    print("✅ API TEST COMPLETE")
    print("="*60 + "\n")
    
    client.close()

if __name__ == "__main__":
    main()
