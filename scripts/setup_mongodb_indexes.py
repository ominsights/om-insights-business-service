"""
Setup MongoDB Indexes
=====================

Creates all necessary indexes for OmInsights collections.

Run: python -m scripts.setup_mongodb_indexes
"""

import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
import os


async def setup_indexes():
    """Create all indexes for OmInsights collections."""
    # Load .env file
    from dotenv import load_dotenv
    import certifi
    load_dotenv()
    
    # Get MongoDB connection
    mongodb_uri = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
    database_name = os.getenv("MONGODB_DATABASE", "ominsights_business")
    
    print(f"Connecting to MongoDB: {mongodb_uri}")
    # Use certifi for SSL certificate verification on macOS
    client = AsyncIOMotorClient(mongodb_uri, tlsCAFile=certifi.where())
    db = client[database_name]
    
    # =========================================================================
    # USERS COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'users' collection indexes...")
    users = db["users"]
    
    await users.create_index("email", unique=True)
    await users.create_index("phone", unique=True)
    await users.create_index("vertical")
    await users.create_index("subscription.tier")
    await users.create_index("status")
    await users.create_index("created_at")
    print("   ✅ users indexes created")
    
    # =========================================================================
    # DOCUMENTS COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'documents' collection indexes...")
    documents = db["documents"]
    
    await documents.create_index("user_id")
    await documents.create_index("business_id")
    await documents.create_index([("user_id", 1), ("processing_status", 1)])
    await documents.create_index([("user_id", 1), ("folder", 1)])
    await documents.create_index([("user_id", 1), ("tags", 1)])
    await documents.create_index([("user_id", 1), ("created_at", -1)])
    print("   ✅ documents indexes created")
    
    # =========================================================================
    # DOCUMENT_CHUNKS COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'document_chunks' collection indexes...")
    chunks = db["document_chunks"]
    
    await chunks.create_index([("user_id", 1), ("document_id", 1)])
    await chunks.create_index("user_id")
    await chunks.create_index("business_id")
    await chunks.create_index("document_id")
    # Note: Vector index for embedding needs to be created via Atlas UI or CLI
    # for MongoDB Atlas Search with vector search capability
    print("   ✅ document_chunks indexes created")
    print("   ⚠️  Vector index on 'embedding' must be created via Atlas UI")
    
    # =========================================================================
    # TOOL_REQUESTS COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'tool_requests' collection indexes...")
    tool_requests = db["tool_requests"]
    
    await tool_requests.create_index("user_id")
    await tool_requests.create_index("business_id")
    await tool_requests.create_index("status")
    await tool_requests.create_index([("status", 1), ("upvotes", -1), ("created_at", -1)])
    await tool_requests.create_index([("similar_requests_count", -1)])
    await tool_requests.create_index("created_at")
    print("   ✅ tool_requests indexes created")
    
    # =========================================================================
    # QUERIES COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'queries' collection indexes...")
    queries = db["queries"]
    
    await queries.create_index([("user_id", 1), ("created_at", -1)])
    await queries.create_index([("business_id", 1), ("created_at", -1)])
    await queries.create_index([("user_id", 1), ("session_id", 1)])
    await queries.create_index("route")
    await queries.create_index("created_at")
    # Note: Vector index for query_embedding needs Atlas Search
    print("   ✅ queries indexes created")
    print("   ⚠️  Vector index on 'query_embedding' must be created via Atlas UI")
    
    # =========================================================================
    # USER_MEMORY COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'user_memory' collection indexes...")
    user_memory = db["user_memory"]
    
    await user_memory.create_index("user_id", unique=True)
    print("   ✅ user_memory indexes created")
    
    # =========================================================================
    # QUERY_CACHE COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'query_cache' collection indexes...")
    query_cache = db["query_cache"]
    
    await query_cache.create_index([("user_id", 1), ("query_hash", 1)])
    await query_cache.create_index("user_id")
    await query_cache.create_index("business_id")
    await query_cache.create_index(
        "valid_until",
        expireAfterSeconds=0  # TTL index - auto-delete expired entries
    )
    # Note: Vector index for query_embedding needs Atlas Search
    print("   ✅ query_cache indexes created (with TTL)")
    print("   ⚠️  Vector index on 'query_embedding' must be created via Atlas UI")
    
    # =========================================================================
    # TOOLS COLLECTION (MCP Server owns this)
    # =========================================================================
    print("\n📁 Setting up 'tools' collection indexes...")
    tools = db["tools"]
    
    await tools.create_index("slug", unique=True)
    await tools.create_index([("vertical", 1), ("tier", 1), ("enabled", 1)])
    await tools.create_index("category")
    await tools.create_index("tags")
    print("   ✅ tools indexes created")
    
    # =========================================================================
    # TOOL_EXECUTIONS COLLECTION (MCP Server owns this)
    # =========================================================================
    print("\n📁 Setting up 'tool_executions' collection indexes...")
    tool_executions = db["tool_executions"]
    
    await tool_executions.create_index([("user_id", 1), ("executed_at", -1)])
    await tool_executions.create_index([("business_id", 1), ("executed_at", -1)])
    await tool_executions.create_index([("tool_id", 1), ("executed_at", -1)])
    await tool_executions.create_index(
        "executed_at",
        expireAfterSeconds=90 * 24 * 60 * 60  # 90 days TTL
    )
    print("   ✅ tool_executions indexes created (with 90-day TTL)")
    
    # =========================================================================
    # SESSIONS COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'sessions' collection indexes...")
    sessions = db["sessions"]
    
    await sessions.create_index("user_id")
    await sessions.create_index(
        "expires_at",
        expireAfterSeconds=0  # TTL index
    )
    print("   ✅ sessions indexes created (with TTL)")
    
    # =========================================================================
    # OTP_CODES COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'otp_codes' collection indexes...")
    otp_codes = db["otp_codes"]
    
    await otp_codes.create_index([("phone", 1), ("purpose", 1)])
    await otp_codes.create_index(
        "expires_at",
        expireAfterSeconds=0  # TTL index
    )
    print("   ✅ otp_codes indexes created (with TTL)")
    
    # =========================================================================
    # BUSINESSES COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'businesses' collection indexes...")
    businesses = db["businesses"]
    
    await businesses.create_index("business_id", unique=True)
    await businesses.create_index("domain")
    await businesses.create_index("subdomain")
    await businesses.create_index("status")
    await businesses.create_index([("domain", 1), ("subdomain", 1)])
    print("   ✅ businesses indexes created")
    
    # =========================================================================
    # SUMMARY
    # =========================================================================
    print("\n" + "=" * 60)
    print("📊 INDEX SETUP COMPLETE")
    print("=" * 60)
    
    # List all collections
    collections = await db.list_collection_names()
    print(f"\nCollections in database: {len(collections)}")
    for coll in sorted(collections):
        count = await db[coll].count_documents({})
        print(f"   • {coll}: {count} documents")
    
    print("\n⚠️  MANUAL STEPS REQUIRED:")
    print("   1. Create vector search indexes in MongoDB Atlas UI for:")
    print("      - document_chunks.embedding")
    print("      - queries.query_embedding")
    print("      - query_cache.query_embedding")
    print("   2. Configure Atlas Search for semantic search")
    
    client.close()
    print("\n✅ Setup complete!")


if __name__ == "__main__":
    asyncio.run(setup_indexes())
