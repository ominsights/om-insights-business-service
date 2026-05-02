"""
Setup MongoDB Indexes for Business Service
==========================================

Creates indexes for business-service database collections.
Other services (mcp-server, context-engine) manage their own indexes.

Run: python -m scripts.setup_mongodb_indexes
"""

import asyncio
import os

from motor.motor_asyncio import AsyncIOMotorClient


async def setup_indexes():
	"""Create indexes for business-service collections."""
	from dotenv import load_dotenv
	import certifi
	load_dotenv()
	
	mongodb_uri=os.getenv("MONGODB_URI", "mongodb://localhost:27017")
	database_name=os.getenv("MONGODB_DATABASE", "business-service")
	
	print(f"Connecting to MongoDB: {mongodb_uri}")
	print(f"Database: {database_name}")
	client=AsyncIOMotorClient(mongodb_uri, tlsCAFile=certifi.where())
	db=client[database_name]
	
	# =========================================================================
	# USERS COLLECTION
	# =========================================================================
	print("\n📁 Setting up 'users' collection indexes...")
	users=db["users"]
	await users.create_index("email", unique=True)
	await users.create_index("phone", unique=True)
	await users.create_index("business_id")
	await users.create_index("status")
	await users.create_index("role")
	await users.create_index("created_at")
	print("   ✅ users indexes created")
	
	# =========================================================================
	# BUSINESSES COLLECTION
	# =========================================================================
	print("\n📁 Setting up 'businesses' collection indexes...")
	businesses=db["businesses"]
	await businesses.create_index("business_id", unique=True)
	await businesses.create_index("domain")
	await businesses.create_index("subdomain")
	await businesses.create_index("status")
	await businesses.create_index([("status", 1), ("created_at", -1)])
	await businesses.create_index("contact.phone")
	print("   ✅ businesses indexes created")
	
	# =========================================================================
	# SESSIONS COLLECTION
	# =========================================================================
	print("\n📁 Setting up 'sessions' collection indexes...")
	sessions=db["sessions"]
	await sessions.create_index("session_id", unique=True)
	await sessions.create_index("user_id")
	await sessions.create_index("refresh_token_hash")
	await sessions.create_index("expires_at", expireAfterSeconds=0)
	print("   ✅ sessions indexes created (with TTL)")

	# =========================================================================
	# CHAT_SESSIONS COLLECTION
	# =========================================================================
	print("\n📁 Setting up 'chat_sessions' collection indexes...")
	chat_sessions=db["chat_sessions"]
	await chat_sessions.create_index([("business_id", 1), ("user_id", 1), ("updated_at", -1)],
		name="idx_chat_sessions_owner_updated")
	await chat_sessions.create_index([("business_id", 1), ("user_id", 1), ("session_id", 1)],
		name="idx_chat_sessions_owner_session")
	await chat_sessions.create_index([("business_id", 1), ("user_id", 1), ("document_id", 1), ("updated_at", -1)],
		name="idx_chat_sessions_owner_document_updated")
	await chat_sessions.create_index([("message_count", 1), ("created_at", 1)],
		name="idx_chat_sessions_cleanup_eligibility")
	print("   ✅ chat_sessions indexes created")
	
	# =========================================================================
	# OTP_CODES COLLECTION
	# =========================================================================
	print("\n📁 Setting up 'otp_codes' collection indexes...")
	otp_codes=db["otp_codes"]
	await otp_codes.create_index([("phone", 1), ("purpose", 1)])
	await otp_codes.create_index("expires_at", expireAfterSeconds=0)
	print("   ✅ otp_codes indexes created (with TTL)")
	
	# =========================================================================
	# TOOL_REQUESTS COLLECTION
	# =========================================================================
	print("\n📁 Setting up 'tool_requests' collection indexes...")
	tool_requests=db["tool_requests"]
	await tool_requests.create_index("business_id")
	await tool_requests.create_index("user_id")
	await tool_requests.create_index("status")
	await tool_requests.create_index([("status", 1), ("upvotes", -1), ("created_at", -1)])
	print("   ✅ tool_requests indexes created")
	
	# =========================================================================
	# DOCUMENTS COLLECTION
	# =========================================================================
	print("\n📁 Setting up 'documents' collection indexes...")
	documents=db["documents"]
	await documents.create_index("business_id")
	await documents.create_index("document_id", unique=True)
	await documents.create_index([("business_id", 1), ("created_at", -1)])
	await documents.create_index("processing_status")
	print("   ✅ documents indexes created")
	
	# =========================================================================
	# DOCUMENT_CHUNKS COLLECTION
	# =========================================================================
	print("\n📁 Setting up 'document_chunks' collection indexes...")
	chunks=db["document_chunks"]
	await chunks.create_index("business_id")
	await chunks.create_index("document_id")
	await chunks.create_index([("business_id", 1), ("document_id", 1), ("chunk_index", 1)])
	# Text index for $text search with stemming (used by MCP Server document_search)
	await chunks.create_index([("content", "text"), ("document_filename", "text"), ("heading", "text")],
		name="content_text_search")
	print("   ✅ document_chunks indexes created (with text search)")
	
	# =========================================================================
	# SUMMARY
	# =========================================================================
	print("\n" + "=" * 60)
	print("📊 BUSINESS-SERVICE INDEX SETUP COMPLETE")
	print("=" * 60)
	
	collections=await db.list_collection_names()
	print(f"\nCollections in {database_name}: {len(collections)}")
	for coll in sorted(collections):
		count=await db[coll].count_documents({})
		print(f"   • {coll}: {count} documents")
	
	client.close()
	print("\n✅ Setup complete!")


if __name__=="__main__":
	asyncio.run(setup_indexes())
