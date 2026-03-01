"""
Seed Test Data Script.

Creates sample business data in MongoDB for testing/development.
Data is created in the main database (not test collections).

Run from project root: python3 business_service/scripts/seed_test_data.py
"""

import sys
import os

# Add paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime

# Configure environment
os.environ.setdefault('MONGODB_URI', 'mongodb+srv://ominsights1:xIbYfjmt4lvQebmP@ominsightscluster1.x9cy7ib.mongodb.net/')
os.environ.setdefault('MONGODB_DATABASE', 'business-service')
os.environ.setdefault('GUPSHUP_API_KEY', 'not_needed_for_seed')
os.environ.setdefault('GUPSHUP_APP_NAME', 'OmInsights')

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter


# ═══════════════════════════════════════════════════════════════════════════════
# SAMPLE BUSINESSES
# ═══════════════════════════════════════════════════════════════════════════════

BUSINESSES = [
    {
        "_id": "drunken_monkey_hyd_001",
        "business_id": "drunken_monkey_hyd_001",
        "business_name": "Drunken Monkey Cafe",
        "domain": "food_beverage",
        "subdomain": "cafe",
        "category": "cafe",
        "location": {
            "city": "Hyderabad",
            "area": "Jubilee Hills",
            "address": "Road No. 36, Jubilee Hills",
            "landmark": "Near KBR Park",
            "pincode": "500033",
            "coordinates": None,
        },
        "contact": {
            "phone": "+919876543210",
            "whatsapp": "+919876543210",
            "email": "hello@drunkenmonkey.in",
            "website": "https://drunkenmonkey.in",
        },
        "owner_name": "Rahul Sharma",
        "owner_phone": "+919876543210",
        "owner_email": "rahul@drunkenmonkey.in",
        "tool_config": {
            "custom_tools": [],
            "disabled_tools": [],
        },
        "status": "live",
        "whatsapp_verified": True,
        "plan": "free",
        "data_sources": {
            "website_crawled": True,
            "google_maps_synced": True,
            "manual_entry": True,
        },
        "is_active": True,
        "created_at": datetime(2025, 1, 1, 10, 0, 0),
        "updated_at": datetime(2025, 1, 15, 12, 0, 0),
        "activated_at": datetime(2025, 1, 5, 14, 30, 0),
    },
    {
        "_id": "apollo_clinic_hyd_001",
        "business_id": "apollo_clinic_hyd_001",
        "business_name": "Apollo Clinic Banjara",
        "domain": "healthcare",
        "subdomain": "clinic",
        "category": "clinic",
        "location": {
            "city": "Hyderabad",
            "area": "Banjara Hills",
            "address": "Road No. 12, Banjara Hills",
            "landmark": "Near City Center Mall",
            "pincode": "500034",
            "coordinates": None,
        },
        "contact": {
            "phone": "+919876543211",
            "whatsapp": "+919876543211",
            "email": "banjara@apolloclinic.in",
            "website": "https://apolloclinic.in",
        },
        "owner_name": "Dr. Priya Patel",
        "owner_phone": "+919876543211",
        "owner_email": "priya@apolloclinic.in",
        "tool_config": {
            "custom_tools": ["appointment_booking"],
            "disabled_tools": [],
        },
        "status": "live",
        "whatsapp_verified": True,
        "plan": "free",
        "data_sources": {
            "website_crawled": True,
            "google_maps_synced": True,
            "manual_entry": True,
        },
        "is_active": True,
        "created_at": datetime(2025, 1, 2, 11, 0, 0),
        "updated_at": datetime(2025, 1, 16, 10, 0, 0),
        "activated_at": datetime(2025, 1, 6, 16, 0, 0),
    },
    {
        "_id": "urban_salon_mum_001",
        "business_id": "urban_salon_mum_001",
        "business_name": "Urban Salon & Spa",
        "domain": "services",
        "subdomain": "salon",
        "category": "salon",
        "location": {
            "city": "Mumbai",
            "area": "Bandra West",
            "address": "Linking Road, Bandra West",
            "landmark": "Near Shoppers Stop",
            "pincode": "400050",
            "coordinates": None,
        },
        "contact": {
            "phone": "+919876543212",
            "whatsapp": "+919876543212",
            "email": "bandra@urbansalon.in",
            "website": "https://urbansalon.in",
        },
        "owner_name": "Amit Kumar",
        "owner_phone": "+919876543212",
        "owner_email": "amit@urbansalon.in",
        "tool_config": {
            "custom_tools": [],
            "disabled_tools": [],
        },
        "status": "verified",
        "whatsapp_verified": True,
        "plan": "free",
        "data_sources": {
            "website_crawled": False,
            "google_maps_synced": True,
            "manual_entry": True,
        },
        "is_active": True,
        "created_at": datetime(2025, 1, 3, 9, 0, 0),
        "updated_at": datetime(2025, 1, 17, 11, 0, 0),
        "activated_at": None,
    },
    {
        "_id": "chai_point_blr_001",
        "business_id": "chai_point_blr_001",
        "business_name": "Chai Point Koramangala",
        "domain": "food_beverage",
        "subdomain": "cafe",
        "category": "cafe",
        "location": {
            "city": "Bangalore",
            "area": "Koramangala",
            "address": "80 Feet Road, Koramangala",
            "landmark": "Near Forum Mall",
            "pincode": "560034",
            "coordinates": None,
        },
        "contact": {
            "phone": "+919876543213",
            "whatsapp": "+919876543213",
            "email": "koramangala@chaipoint.in",
            "website": "https://chaipoint.in",
        },
        "owner_name": "Vikram Singh",
        "owner_phone": "+919876543213",
        "owner_email": "vikram@chaipoint.in",
        "tool_config": {
            "custom_tools": ["loyalty_program"],
            "disabled_tools": ["wifi_info"],
        },
        "status": "pending",
        "whatsapp_verified": True,
        "plan": "free",
        "data_sources": {
            "website_crawled": False,
            "google_maps_synced": False,
            "manual_entry": True,
        },
        "is_active": True,
        "created_at": datetime(2025, 1, 10, 14, 0, 0),
        "updated_at": datetime(2025, 1, 10, 14, 0, 0),
        "activated_at": None,
    },
]

PHONE_MAPPINGS = [
    {
        "_id": "+919876543210",
        "phone_number": "+919876543210",
        "business_id": "drunken_monkey_hyd_001",
        "business_name": "Drunken Monkey Cafe",
        "status": "active",
        "created_at": datetime(2025, 1, 5, 14, 30, 0),
        "updated_at": datetime(2025, 1, 5, 14, 30, 0),
    },
    {
        "_id": "+919876543211",
        "phone_number": "+919876543211",
        "business_id": "apollo_clinic_hyd_001",
        "business_name": "Apollo Clinic Banjara",
        "status": "active",
        "created_at": datetime(2025, 1, 6, 16, 0, 0),
        "updated_at": datetime(2025, 1, 6, 16, 0, 0),
    },
    {
        "_id": "+919876543212",
        "phone_number": "+919876543212",
        "business_id": "urban_salon_mum_001",
        "business_name": "Urban Salon & Spa",
        "status": "active",
        "created_at": datetime(2025, 1, 7, 10, 0, 0),
        "updated_at": datetime(2025, 1, 7, 10, 0, 0),
    },
]


def seed_data():
    """Seed sample data into MongoDB."""
    print("="*60)
    print("SEEDING BUSINESS SERVICE DATA")
    print("="*60)
    
    # Connect to MongoDB
    mongo_uri = os.environ['MONGODB_URI']
    db_name = os.environ['MONGODB_DATABASE']
    
    print(f"\nConnecting to: {db_name}")
    mongodb = MongoDBAdapter(mongo_uri=mongo_uri, db_name=db_name)
    
    # Seed businesses
    print("\n[1] Seeding businesses collection...")
    businesses_coll = "businesses"
    
    for business in BUSINESSES:
        existing = mongodb.find_one(businesses_coll, {"_id": business["_id"]})
        if existing:
            print(f"  ⏭ Skipping (exists): {business['business_name']}")
        else:
            mongodb.insert_one(businesses_coll, business)
            print(f"  ✓ Created: {business['business_name']} ({business['status']})")
    
    # Seed phone mappings
    print("\n[2] Seeding phone_mapping collection...")
    phone_coll = "phone_mapping"
    
    for mapping in PHONE_MAPPINGS:
        existing = mongodb.find_one(phone_coll, {"_id": mapping["_id"]})
        if existing:
            print(f"  ⏭ Skipping (exists): {mapping['phone_number']}")
        else:
            mongodb.insert_one(phone_coll, mapping)
            print(f"  ✓ Created: {mapping['phone_number']} → {mapping['business_name']}")
    
    # Summary
    print("\n" + "="*60)
    print("SEED COMPLETE")
    print("="*60)
    
    biz_count = len(mongodb.find_many(businesses_coll, {}, limit=100))
    phone_count = len(mongodb.find_many(phone_coll, {}, limit=100))
    
    print(f"\nDatabase: {db_name}")
    print(f"  - businesses: {biz_count} documents")
    print(f"  - phone_mapping: {phone_count} documents")
    print("\nSample businesses:")
    for b in BUSINESSES:
        print(f"  • {b['business_name']} ({b['status']}) - {b['location']['city']}")
    print("="*60 + "\n")


def clear_data():
    """Clear all seeded data."""
    print("="*60)
    print("CLEARING BUSINESS SERVICE DATA")
    print("="*60)
    
    mongo_uri = os.environ['MONGODB_URI']
    db_name = os.environ['MONGODB_DATABASE']
    
    mongodb = MongoDBAdapter(mongo_uri=mongo_uri, db_name=db_name)
    
    # Delete seeded businesses
    for business in BUSINESSES:
        mongodb.delete_one("businesses", {"_id": business["_id"]})
        print(f"  ✓ Deleted: {business['business_name']}")
    
    # Delete phone mappings
    for mapping in PHONE_MAPPINGS:
        mongodb.delete_one("phone_mapping", {"_id": mapping["_id"]})
        print(f"  ✓ Deleted mapping: {mapping['phone_number']}")
    
    print("\n✓ All seeded data cleared")
    print("="*60 + "\n")


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Seed or clear test data")
    parser.add_argument("--clear", action="store_true", help="Clear seeded data instead of creating")
    args = parser.parse_args()
    
    if args.clear:
        clear_data()
    else:
        seed_data()
