#!/usr/bin/env python3
"""
Database Seed Script for OmInsights Business Service.

Creates all required collections with indexes and seeds demo data for testing.

Usage:
    python scripts/seed_database.py

Collections created:
    - businesses (Business profiles)
    - verifications (Business OTP verifications)
    - phone_mapping (WhatsApp to business mapping)
    - users (User accounts)
    - sessions (JWT refresh token sessions)
    - otp_codes (User phone verification OTPs)

Demo accounts created:
    - Admin: admin@demo.ominsights.in / Demo@Admin123
    - Business Owner: owner@demo.ominsights.in / Demo@Owner123
    - Test User: test@demo.ominsights.in / Demo@Test123
"""

import sys
import os
from datetime import datetime, timedelta

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bcrypt
import certifi
from pymongo import MongoClient, ASCENDING, DESCENDING

# Load environment
from dotenv import load_dotenv
load_dotenv()

# Configuration
MONGODB_URI = os.getenv("MONGODB_URI")
DATABASE_NAME = os.getenv("MONGODB_DATABASE", "business-service")

print(f"🔧 Connecting to MongoDB...")
print(f"   Database: {DATABASE_NAME}")

# Connect to MongoDB
client = MongoClient(MONGODB_URI, tls=True, tlsCAFile=certifi.where())
db = client[DATABASE_NAME]

print(f"✅ Connected to MongoDB")


def hash_password(password: str) -> str:
    """Hash password using bcrypt."""
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')


def create_collections_and_indexes():
    """Create all collections with proper indexes."""
    print("\n📦 Creating collections and indexes...")
    
    # 1. Users collection
    print("   Creating 'users' collection...")
    if "users" not in db.list_collection_names():
        db.create_collection("users")
    db.users.create_index([("email", ASCENDING)], unique=True)
    db.users.create_index([("phone", ASCENDING)], unique=True)
    db.users.create_index([("business_id", ASCENDING)])
    db.users.create_index([("status", ASCENDING)])
    db.users.create_index([("role", ASCENDING)])
    print("   ✅ users collection ready")
    
    # 2. Sessions collection
    print("   Creating 'sessions' collection...")
    if "sessions" not in db.list_collection_names():
        db.create_collection("sessions")
    db.sessions.create_index([("user_id", ASCENDING)])
    db.sessions.create_index([("refresh_token_hash", ASCENDING)])
    db.sessions.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)  # TTL index
    print("   ✅ sessions collection ready")
    
    # 3. OTP Codes collection
    print("   Creating 'otp_codes' collection...")
    if "otp_codes" not in db.list_collection_names():
        db.create_collection("otp_codes")
    db.otp_codes.create_index([("phone", ASCENDING), ("purpose", ASCENDING)])
    db.otp_codes.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)  # TTL index
    print("   ✅ otp_codes collection ready")
    
    # 4. Businesses collection
    print("   Creating 'businesses' collection...")
    if "businesses" not in db.list_collection_names():
        db.create_collection("businesses")
    db.businesses.create_index([("contact.whatsapp", ASCENDING)])
    db.businesses.create_index([("status", ASCENDING)])
    db.businesses.create_index([("domain", ASCENDING)])
    db.businesses.create_index([("location.city", ASCENDING)])
    db.businesses.create_index([("owner_id", ASCENDING)])
    db.businesses.create_index([("created_at", DESCENDING)])
    print("   ✅ businesses collection ready")
    
    # 5. Verifications collection
    print("   Creating 'verifications' collection...")
    if "verifications" not in db.list_collection_names():
        db.create_collection("verifications")
    db.verifications.create_index([("phone_number", ASCENDING)])
    db.verifications.create_index([("expires_at", ASCENDING)], expireAfterSeconds=0)
    print("   ✅ verifications collection ready")
    
    # 6. Phone Mapping collection
    print("   Creating 'phone_mapping' collection...")
    if "phone_mapping" not in db.list_collection_names():
        db.create_collection("phone_mapping")
    db.phone_mapping.create_index([("business_id", ASCENDING)])
    db.phone_mapping.create_index([("status", ASCENDING)])
    print("   ✅ phone_mapping collection ready")
    
    # 7. Chat Sessions collection
    print("   Creating 'chat_sessions' collection...")
    if "chat_sessions" not in db.list_collection_names():
        db.create_collection("chat_sessions")
    db.chat_sessions.create_index([("business_id", ASCENDING), ("user_id", ASCENDING)])
    db.chat_sessions.create_index([("session_id", ASCENDING)], unique=True)
    db.chat_sessions.create_index([("business_id", ASCENDING), ("user_id", ASCENDING), ("updated_at", DESCENDING)])
    print("   ✅ chat_sessions collection ready")
    
    print("\n✅ All collections and indexes created!")


def seed_users():
    """Seed demo user accounts."""
    print("\n👤 Seeding users...")
    
    users = [
        # Super Admin
        {
            "_id": "user_demo_admin_001",
            "user_id": "user_demo_admin_001",
            "email": "admin@demo.ominsights.in",
            "phone": "+911111111111",
            "password_hash": hash_password("Demo@Admin123"),
            "name": "Demo Admin",
            "role": "super_admin",
            "business_id": None,
            "avatar_url": None,
            "status": "verified",
            "is_verified": True,
            "created_at": datetime.utcnow() - timedelta(days=30),
            "updated_at": datetime.utcnow(),
            "last_login": datetime.utcnow() - timedelta(hours=2),
            "metadata": {
                "registration_source": "internal",
                "referral_code": None
            }
        },
        # Admin
        {
            "_id": "user_demo_admin_002",
            "user_id": "user_demo_admin_002",
            "email": "support@demo.ominsights.in",
            "phone": "+911111111112",
            "password_hash": hash_password("Demo@Admin123"),
            "name": "Demo Support",
            "role": "admin",
            "business_id": None,
            "avatar_url": None,
            "status": "verified",
            "is_verified": True,
            "created_at": datetime.utcnow() - timedelta(days=25),
            "updated_at": datetime.utcnow(),
            "last_login": datetime.utcnow() - timedelta(hours=5),
            "metadata": {
                "registration_source": "internal",
                "referral_code": None
            }
        },
        # Business Owner 1 - Cafe (Live)
        {
            "_id": "user_demo_owner_001",
            "user_id": "user_demo_owner_001",
            "email": "owner@demo.ominsights.in",
            "phone": "+912222222221",
            "password_hash": hash_password("Demo@Owner123"),
            "name": "Demo Owner",
            "role": "business_owner",
            "business_id": "demo_cafe_hyd_001",
            "avatar_url": None,
            "status": "verified",
            "is_verified": True,
            "created_at": datetime.utcnow() - timedelta(days=20),
            "updated_at": datetime.utcnow(),
            "last_login": datetime.utcnow() - timedelta(hours=1),
            "metadata": {
                "registration_source": "web",
                "referral_code": None
            }
        },
        # Business Owner 2 - Clinic (Live)
        {
            "_id": "user_demo_owner_002",
            "user_id": "user_demo_owner_002",
            "email": "owner2@demo.ominsights.in",
            "phone": "+912222222222",
            "password_hash": hash_password("Demo@Owner123"),
            "name": "Demo Owner 2",
            "role": "business_owner",
            "business_id": "demo_clinic_hyd_001",
            "avatar_url": None,
            "status": "verified",
            "is_verified": True,
            "created_at": datetime.utcnow() - timedelta(days=15),
            "updated_at": datetime.utcnow(),
            "last_login": datetime.utcnow() - timedelta(days=1),
            "metadata": {
                "registration_source": "web",
                "referral_code": None
            }
        },
        # Business Owner 3 - Verified business
        {
            "_id": "user_demo_owner_003",
            "user_id": "user_demo_owner_003",
            "email": "owner3@demo.ominsights.in",
            "phone": "+912222222223",
            "password_hash": hash_password("Demo@Owner123"),
            "name": "Demo Owner 3",
            "role": "business_owner",
            "business_id": "demo_restaurant_blr_001",
            "avatar_url": None,
            "status": "verified",
            "is_verified": True,
            "created_at": datetime.utcnow() - timedelta(days=10),
            "updated_at": datetime.utcnow(),
            "last_login": datetime.utcnow() - timedelta(days=2),
            "metadata": {
                "registration_source": "web",
                "referral_code": None
            }
        },
        # Business Owner 4 - Salon (Verified)
        {
            "_id": "user_demo_owner_004",
            "user_id": "user_demo_owner_004",
            "email": "owner4@demo.ominsights.in",
            "phone": "+912222222224",
            "password_hash": hash_password("Demo@Owner123"),
            "name": "Demo Owner 4",
            "role": "business_owner",
            "business_id": "demo_salon_mum_001",
            "avatar_url": None,
            "status": "verified",
            "is_verified": True,
            "created_at": datetime.utcnow() - timedelta(days=5),
            "updated_at": datetime.utcnow(),
            "last_login": None,
            "metadata": {
                "registration_source": "web",
                "referral_code": None
            }
        },
        # Test user without business (for testing registration flow)
        {
            "_id": "user_demo_test_001",
            "user_id": "user_demo_test_001",
            "email": "test@demo.ominsights.in",
            "phone": "+913333333331",
            "password_hash": hash_password("Demo@Test123"),
            "name": "Demo Test User",
            "role": "business_owner",
            "business_id": None,  # No business yet
            "avatar_url": None,
            "status": "verified",
            "is_verified": True,
            "created_at": datetime.utcnow() - timedelta(days=1),
            "updated_at": datetime.utcnow(),
            "last_login": None,
            "metadata": {
                "registration_source": "web",
                "referral_code": None
            }
        },
    ]
    
    for user in users:
        try:
            db.users.replace_one({"_id": user["_id"]}, user, upsert=True)
            print(f"   ✅ {user['name']} ({user['email']}) - {user['role']}")
        except Exception as e:
            print(f"   ⚠️ Error creating {user['email']}: {e}")
    
    print(f"\n✅ Seeded {len(users)} users")


def seed_businesses():
    """Seed demo businesses."""
    print("\n🏢 Seeding businesses...")
    
    businesses = [
        # Live businesses
        {
            "_id": "demo_cafe_hyd_001",
            "business_id": "demo_cafe_hyd_001",
            "business_name": "Demo Cafe",
            "category": "cafe",
            "domain": "food_beverage",
            "subdomain": "cafe",
            "owner_id": "user_demo_owner_001",
            "location": {
                "city": "Hyderabad",
                "area": "Jubilee Hills",
                "address": "Road No. 36, Jubilee Hills",
                "landmark": "Near Central Park",
                "pincode": "500033",
                "state": "Telangana",
                "coordinates": {"lat": 17.4319, "lng": 78.4067},
                "google_maps_url": None
            },
            "contact": {
                "phone": "+914000000001",
                "whatsapp": "+912222222221",
                "email": "cafe@demo.ominsights.in",
                "website": "https://demo.ominsights.in/cafe"
            },
            "owner_name": "Demo Owner",
            "owner_phone": "+912222222221",
            "owner_email": "owner@demo.ominsights.in",
            "status": "live",
            "whatsapp_verified": True,
            "tool_config": {
                "custom_tools": [],
                "disabled_tools": []
            },
            "data_sources": {
                "website_crawled": True,
                "google_maps_synced": True,
                "manual_entry": True,
                "last_crawl": datetime.utcnow() - timedelta(days=7)
            },
            "plan": "starter",
            "is_active": True,
            "created_at": datetime.utcnow() - timedelta(days=20),
            "updated_at": datetime.utcnow(),
            "activated_at": datetime.utcnow() - timedelta(days=18)
        },
        {
            "_id": "demo_clinic_hyd_001",
            "business_id": "demo_clinic_hyd_001",
            "business_name": "Demo Clinic",
            "category": "clinic",
            "domain": "healthcare",
            "subdomain": "clinic",
            "owner_id": "user_demo_owner_002",
            "location": {
                "city": "Hyderabad",
                "area": "Banjara Hills",
                "address": "Road No. 12, Banjara Hills",
                "landmark": "Near City Mall",
                "pincode": "500034",
                "state": "Telangana",
                "coordinates": {"lat": 17.4156, "lng": 78.4347}
            },
            "contact": {
                "phone": "+914000000002",
                "whatsapp": "+912222222222",
                "email": "clinic@demo.ominsights.in",
                "website": "https://demo.ominsights.in/clinic"
            },
            "owner_name": "Demo Owner 2",
            "owner_phone": "+912222222222",
            "owner_email": "owner2@demo.ominsights.in",
            "status": "live",
            "whatsapp_verified": True,
            "tool_config": {
                "custom_tools": ["appointment_booking"],
                "disabled_tools": []
            },
            "data_sources": {
                "website_crawled": True,
                "google_maps_synced": True,
                "manual_entry": True
            },
            "plan": "growth",
            "is_active": True,
            "created_at": datetime.utcnow() - timedelta(days=15),
            "updated_at": datetime.utcnow(),
            "activated_at": datetime.utcnow() - timedelta(days=12)
        },
        # Verified (ready to go live)
        {
            "_id": "demo_restaurant_blr_001",
            "business_id": "demo_restaurant_blr_001",
            "business_name": "Demo Restaurant",
            "category": "restaurant",
            "domain": "food_beverage",
            "subdomain": "restaurant",
            "owner_id": "user_demo_owner_003",
            "location": {
                "city": "Bangalore",
                "area": "Koramangala",
                "address": "5th Block, Koramangala",
                "landmark": "Near Tech Park",
                "pincode": "560095",
                "state": "Karnataka"
            },
            "contact": {
                "phone": "+918000000001",
                "whatsapp": "+912222222223",
                "email": "restaurant@demo.ominsights.in",
                "website": "https://demo.ominsights.in/restaurant"
            },
            "owner_name": "Demo Owner 3",
            "owner_phone": "+912222222223",
            "owner_email": "owner3@demo.ominsights.in",
            "status": "verified",
            "whatsapp_verified": True,
            "tool_config": {
                "custom_tools": [],
                "disabled_tools": []
            },
            "data_sources": {
                "website_crawled": True,
                "google_maps_synced": False,
                "manual_entry": True
            },
            "plan": "starter",
            "is_active": True,
            "created_at": datetime.utcnow() - timedelta(days=10),
            "updated_at": datetime.utcnow(),
            "activated_at": None
        },
        {
            "_id": "demo_salon_mum_001",
            "business_id": "demo_salon_mum_001",
            "business_name": "Demo Salon",
            "category": "salon",
            "domain": "services",
            "subdomain": "salon",
            "owner_id": "user_demo_owner_004",
            "location": {
                "city": "Mumbai",
                "area": "Bandra West",
                "address": "Linking Road, Bandra West",
                "landmark": "Near Shopping Center",
                "pincode": "400050",
                "state": "Maharashtra"
            },
            "contact": {
                "phone": "+912200000001",
                "whatsapp": "+912222222224",
                "email": "salon@demo.ominsights.in",
                "website": "https://demo.ominsights.in/salon"
            },
            "owner_name": "Demo Owner 4",
            "owner_phone": "+912222222224",
            "owner_email": "owner4@demo.ominsights.in",
            "status": "verified",
            "whatsapp_verified": True,
            "tool_config": {
                "custom_tools": [],
                "disabled_tools": []
            },
            "data_sources": {
                "website_crawled": False,
                "google_maps_synced": True,
                "manual_entry": True
            },
            "plan": "free",
            "is_active": True,
            "created_at": datetime.utcnow() - timedelta(days=5),
            "updated_at": datetime.utcnow(),
            "activated_at": None
        },
        # Pending (awaiting review)
        {
            "_id": "demo_bakery_del_001",
            "business_id": "demo_bakery_del_001",
            "business_name": "Demo Bakery",
            "category": "bakery",
            "domain": "food_beverage",
            "subdomain": "bakery",
            "owner_id": None,  # No user linked yet
            "location": {
                "city": "Delhi",
                "area": "Connaught Place",
                "address": "Block A, Connaught Place",
                "pincode": "110001",
                "state": "Delhi"
            },
            "contact": {
                "phone": "+911100000001",
                "whatsapp": "+914444444441",
                "email": "bakery@demo.ominsights.in"
            },
            "owner_name": "Demo Owner 5",
            "owner_phone": "+914444444441",
            "owner_email": "owner5@demo.ominsights.in",
            "status": "pending",
            "whatsapp_verified": True,
            "tool_config": {
                "custom_tools": [],
                "disabled_tools": []
            },
            "data_sources": {
                "website_crawled": False,
                "google_maps_synced": False,
                "manual_entry": True
            },
            "plan": "free",
            "is_active": True,
            "created_at": datetime.utcnow() - timedelta(days=2),
            "updated_at": datetime.utcnow(),
            "activated_at": None
        },
        # Draft (just registered)
        {
            "_id": "demo_gym_hyd_001",
            "business_id": "demo_gym_hyd_001",
            "business_name": "Demo Gym",
            "category": "gym",
            "domain": "services",
            "subdomain": "gym",
            "owner_id": None,
            "location": {
                "city": "Hyderabad",
                "area": "Gachibowli",
                "address": "Tech Park Road, Gachibowli",
                "pincode": "500032",
                "state": "Telangana"
            },
            "contact": {
                "phone": "+914000000003",
                "whatsapp": "+914444444442",
                "email": "gym@demo.ominsights.in"
            },
            "owner_name": "Demo Owner 6",
            "owner_phone": "+914444444442",
            "owner_email": "owner6@demo.ominsights.in",
            "status": "draft",
            "whatsapp_verified": False,
            "tool_config": {
                "custom_tools": [],
                "disabled_tools": []
            },
            "data_sources": {
                "website_crawled": False,
                "google_maps_synced": False,
                "manual_entry": True
            },
            "plan": "free",
            "is_active": True,
            "created_at": datetime.utcnow() - timedelta(hours=6),
            "updated_at": datetime.utcnow(),
            "activated_at": None
        },
    ]
    
    for business in businesses:
        try:
            db.businesses.replace_one({"_id": business["_id"]}, business, upsert=True)
            print(f"   ✅ {business['business_name']} ({business['status']})")
        except Exception as e:
            print(f"   ⚠️ Error creating {business['business_name']}: {e}")
    
    print(f"\n✅ Seeded {len(businesses)} businesses")


def seed_phone_mappings():
    """Seed phone mappings for verified businesses."""
    print("\n📱 Seeding phone mappings...")
    
    mappings = [
        {
            "_id": "+912222222221",
            "business_id": "demo_cafe_hyd_001",
            "business_name": "Demo Cafe",
            "status": "active",
            "created_at": datetime.utcnow() - timedelta(days=18)
        },
        {
            "_id": "+912222222222",
            "business_id": "demo_clinic_hyd_001",
            "business_name": "Demo Clinic",
            "status": "active",
            "created_at": datetime.utcnow() - timedelta(days=12)
        },
        {
            "_id": "+912222222223",
            "business_id": "demo_restaurant_blr_001",
            "business_name": "Demo Restaurant",
            "status": "active",
            "created_at": datetime.utcnow() - timedelta(days=8)
        },
        {
            "_id": "+912222222224",
            "business_id": "demo_salon_mum_001",
            "business_name": "Demo Salon",
            "status": "active",
            "created_at": datetime.utcnow() - timedelta(days=4)
        },
    ]
    
    for mapping in mappings:
        try:
            db.phone_mapping.replace_one({"_id": mapping["_id"]}, mapping, upsert=True)
            print(f"   ✅ {mapping['_id']} → {mapping['business_name']}")
        except Exception as e:
            print(f"   ⚠️ Error creating mapping: {e}")
    
    print(f"\n✅ Seeded {len(mappings)} phone mappings")


def print_summary():
    """Print summary of seeded data."""
    print("\n" + "="*60)
    print("📊 DATABASE SEED SUMMARY")
    print("="*60)
    
    print(f"\n📁 Database: {DATABASE_NAME}")
    print(f"\n📦 Collections:")
    for coll in db.list_collection_names():
        count = db[coll].count_documents({})
        print(f"   • {coll}: {count} documents")
    
    print("\n👤 Demo Accounts:")
    print("   ┌─────────────────────────────────────────────────────────────┐")
    print("   │ Role           │ Email                       │ Password     │")
    print("   ├─────────────────────────────────────────────────────────────┤")
    print("   │ Super Admin    │ admin@demo.ominsights.in    │ Demo@Admin123│")
    print("   │ Admin          │ support@demo.ominsights.in  │ Demo@Admin123│")
    print("   │ Business Owner │ owner@demo.ominsights.in    │ Demo@Owner123│")
    print("   │ Business Owner │ owner2@demo.ominsights.in   │ Demo@Owner123│")
    print("   │ Business Owner │ owner3@demo.ominsights.in   │ Demo@Owner123│")
    print("   │ Business Owner │ owner4@demo.ominsights.in   │ Demo@Owner123│")
    print("   │ Test User      │ test@demo.ominsights.in     │ Demo@Test123 │")
    print("   └─────────────────────────────────────────────────────────────┘")
    
    print("\n🏢 Businesses by Status:")
    for status in ["live", "verified", "pending", "draft"]:
        count = db.businesses.count_documents({"status": status})
        print(f"   • {status}: {count}")
    
    print("\n✅ Database seeding complete!")
    print("="*60)


def main():
    """Main function to run all seeding operations."""
    print("="*60)
    print("🌱 OmInsights Business Service - Database Seeder")
    print("="*60)
    
    # Create collections and indexes
    create_collections_and_indexes()
    
    # Seed data
    seed_users()
    seed_businesses()
    seed_phone_mappings()
    
    # Print summary
    print_summary()


if __name__ == "__main__":
    main()
