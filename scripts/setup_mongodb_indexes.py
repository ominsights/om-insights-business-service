"""
Setup MongoDB Indexes for Business Service
==========================================

Creates indexes for business-service database collections.
Other services (mcp-server, context-engine) manage their own indexes.

Run: python -m scripts.setup_mongodb_indexes
"""

import asyncio
import os

try:
    from motor.motor_asyncio import AsyncIOMotorClient
except ModuleNotFoundError:
    from pymongo import MongoClient
    from pymongo.errors import OperationFailure

    class _AwaitableValue:
        def __init__(self, value):
            self.value = value

        def __await__(self):
            async def _result():
                return self.value

            return _result().__await__()

    class _SyncCursorShim:
        def __init__(self, cursor):
            self._cursor = cursor

        def to_list(self, length=None):
            rows = list(self._cursor)
            if length is not None:
                rows = rows[:length]
            return _AwaitableValue(rows)

    class _SyncCollectionShim:
        def __init__(self, collection):
            self._collection = collection
            self.name = collection.name

        def create_index(self, *args, **kwargs):
            try:
                return _AwaitableValue(self._collection.create_index(*args, **kwargs))
            except OperationFailure as exc:
                if exc.code in {85, 86}:
                    return _AwaitableValue(None)
                raise

        def drop_index(self, *args, **kwargs):
            return _AwaitableValue(self._collection.drop_index(*args, **kwargs))

        def index_information(self):
            return _AwaitableValue(self._collection.index_information())

        def count_documents(self, *args, **kwargs):
            return _AwaitableValue(self._collection.count_documents(*args, **kwargs))

        def aggregate(self, *args, **kwargs):
            return _SyncCursorShim(self._collection.aggregate(*args, **kwargs))

        def delete_many(self, *args, **kwargs):
            return _AwaitableValue(self._collection.delete_many(*args, **kwargs))

    class _SyncDatabaseShim:
        def __init__(self, database):
            self._database = database

        def __getitem__(self, name):
            return _SyncCollectionShim(self._database[name])

        def list_collection_names(self):
            return _AwaitableValue(self._database.list_collection_names())

    class AsyncIOMotorClient:  # type: ignore[no-redef]
        """Tiny async-compatible shim for environments that only install PyMongo."""

        def __init__(self, *args, **kwargs):
            self._client = MongoClient(*args, **kwargs)

        def __getitem__(self, name):
            return _SyncDatabaseShim(self._client[name])

        def close(self):
            self._client.close()


from shared_layer.utils import safe_mongodb_target


def _default_index_name(keys):
    """Match PyMongo's default index name for the common setup-script cases."""
    if isinstance(keys, str):
        return f"{keys}_1"
    return "_".join(f"{key}_{direction}" for key, direction in keys)


async def _create_or_replace_index(collection, keys, **kwargs):
    """
    Create an index, repairing same-name option drift from older local/beta runs.

    The application runtime must not drop indexes. This release/setup script may
    repair known index option drift so payment idempotency has the required unique
    guarantees before live money is enabled.
    """
    name = kwargs.get("name") or _default_index_name(keys)
    existing = (await collection.index_information()).get(name)
    if existing:
        requested_key = keys if not isinstance(keys, str) else [(keys, 1)]
        existing_key = list(existing.get("key") or [])
        requested_unique = bool(kwargs.get("unique", False))
        existing_unique = bool(existing.get("unique", False))
        requested_partial = kwargs.get("partialFilterExpression")
        existing_partial = existing.get("partialFilterExpression")
        requested_expire_after = kwargs.get("expireAfterSeconds")
        existing_expire_after = existing.get("expireAfterSeconds")
        if existing_key == requested_key and (
            existing_unique != requested_unique or existing_partial != requested_partial
            or existing_expire_after != requested_expire_after
        ):
            print(f"   ⚠️ Replacing drifted index {collection.name}.{name}")
            await collection.drop_index(name)
        elif existing_key == requested_key:
            return name
    return await collection.create_index(keys, **kwargs)


async def _dedupe_chat_sessions(collection):
    """Keep the newest scoped chat session before creating the unique owner/session index."""
    cursor = collection.aggregate(
        [
            {
                "$match": {
                    "business_id": {"$exists": True},
                    "user_id": {"$exists": True},
                    "session_id": {"$exists": True},
                }
            },
            {"$sort": {"updated_at": -1, "created_at": -1}},
            {
                "$group": {
                    "_id": {
                        "business_id": "$business_id",
                        "user_id": "$user_id",
                        "session_id": "$session_id",
                    },
                    "ids": {"$push": "$_id"},
                    "count": {"$sum": 1},
                }
            },
            {"$match": {"count": {"$gt": 1}}},
        ]
    )
    groups = await cursor.to_list(length=None)
    delete_ids = []
    for group in groups:
        ids = list(group.get("ids") or [])
        delete_ids.extend(ids[1:])
    if delete_ids:
        result = await collection.delete_many({"_id": {"$in": delete_ids}})
        print(f"   Removed {result.deleted_count} duplicate chat session document(s)")


async def setup_indexes():
    """Create indexes for business-service collections."""
    import certifi
    from dotenv import load_dotenv

    load_dotenv()

    mongodb_uri = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
    database_name = os.getenv("MONGODB_DATABASE", "business-service")

    print(f"Connecting to MongoDB: {safe_mongodb_target(mongodb_uri)}")
    print(f"Database: {database_name}")
    client = AsyncIOMotorClient(mongodb_uri, tlsCAFile=certifi.where())
    db = client[database_name]

    # =========================================================================
    # USERS COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'users' collection indexes...")
    users = db["users"]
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
    businesses = db["businesses"]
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
    sessions = db["sessions"]
    await sessions.create_index("session_id", unique=True)
    await sessions.create_index("user_id")
    await sessions.create_index("refresh_token_hash")
    await sessions.create_index("expires_at", expireAfterSeconds=0)
    print("   ✅ sessions indexes created (with TTL)")

    # =========================================================================
    # CHAT_SESSIONS COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'chat_sessions' collection indexes...")
    chat_sessions = db["chat_sessions"]
    await _dedupe_chat_sessions(chat_sessions)
    await chat_sessions.create_index(
        [("business_id", 1), ("user_id", 1), ("updated_at", -1)], name="idx_chat_sessions_owner_updated"
    )
    await _create_or_replace_index(
        chat_sessions,
        [("business_id", 1), ("user_id", 1), ("session_id", 1)],
        name="idx_chat_sessions_owner_session",
        unique=True,
        partialFilterExpression={
            "business_id": {"$exists": True},
            "user_id": {"$exists": True},
            "session_id": {"$exists": True},
        },
    )
    await chat_sessions.create_index(
        [("business_id", 1), ("user_id", 1), ("document_id", 1), ("updated_at", -1)],
        name="idx_chat_sessions_owner_document_updated",
    )
    await chat_sessions.create_index(
        [("message_count", 1), ("created_at", 1)], name="idx_chat_sessions_cleanup_eligibility"
    )
    print("   ✅ chat_sessions indexes created")

    # =========================================================================
    # OTP_CODES COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'otp_codes' collection indexes...")
    otp_codes = db["otp_codes"]
    await otp_codes.create_index([("phone", 1), ("purpose", 1)])
    await otp_codes.create_index("expires_at", expireAfterSeconds=0)
    print("   ✅ otp_codes indexes created (with TTL)")

    # =========================================================================
    # TOOL_REQUESTS COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'tool_requests' collection indexes...")
    tool_requests = db["tool_requests"]
    await tool_requests.create_index("business_id")
    await tool_requests.create_index("user_id")
    await tool_requests.create_index("status")
    await tool_requests.create_index([("status", 1), ("upvotes", -1), ("created_at", -1)])
    print("   ✅ tool_requests indexes created")

    # =========================================================================
    # DOCUMENTS COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'documents' collection indexes...")
    documents = db["documents"]
    await documents.create_index("business_id")
    await documents.create_index("document_id", unique=True)
    await documents.create_index([("business_id", 1), ("created_at", -1)])
    await documents.create_index("processing_status")
    print("   ✅ documents indexes created")

    # =========================================================================
    # DOCUMENT_CHUNKS COLLECTION
    # =========================================================================
    print("\n📁 Setting up 'document_chunks' collection indexes...")
    chunks = db["document_chunks"]
    await chunks.create_index("business_id")
    await chunks.create_index("document_id")
    await chunks.create_index([("business_id", 1), ("document_id", 1), ("chunk_index", 1)])
    # Text index for $text search with stemming (used by MCP Server document_search)
    await chunks.create_index(
        [("content", "text"), ("document_filename", "text"), ("heading", "text")], name="content_text_search"
    )
    print("   ✅ document_chunks indexes created (with text search)")

    # =========================================================================
    # LEGAL VERTICAL COLLECTIONS
    # =========================================================================
    print("\n📁 Setting up legal vertical collection indexes...")
    legal_matters = db["vertical_legal_matters"]
    await legal_matters.create_index([("business_id", 1), ("is_active", 1), ("next_date_sort", 1), ("updated_at", -1)])
    await legal_matters.create_index([("business_id", 1), ("is_active", 1), ("status", 1)])
    await legal_matters.create_index("matter_id", unique=True)
    await _create_or_replace_index(
        legal_matters,
        [("business_id", 1), ("import_snapshot_id", 1)],
        unique=True,
        partialFilterExpression={"import_snapshot_id": {"$type": "string"}},
    )
    await _create_or_replace_index(
        legal_matters,
        [("business_id", 1), ("cnr_number", 1), ("is_active", 1)],
        unique=True,
        partialFilterExpression={"cnr_number": {"$type": "string"}, "is_active": True},
    )
    await legal_matters.create_index([("business_id", 1), ("is_active", 1), ("last_synced_at", 1)])

    legal_deleted_matters = db["vertical_legal_deleted_matters"]
    await legal_deleted_matters.create_index([("business_id", 1), ("cnr_number", 1)])
    await _create_or_replace_index(
        legal_deleted_matters,
        [("expires_at", 1)],
        name="expires_at_1",
        expireAfterSeconds=0,
    )

    legal_snapshots = db["vertical_legal_court_snapshots"]
    await legal_snapshots.create_index("snapshot_id", unique=True)
    await legal_snapshots.create_index([("business_id", 1), ("created_at", -1)])
    await legal_snapshots.create_index([("business_id", 1), ("matter_id", 1)])
    await legal_snapshots.create_index(
        [
            ("business_id", 1),
            ("matter_id", 1),
            ("retention_state", 1),
            ("is_active", 1),
            ("created_at", -1),
        ]
    )
    await _create_or_replace_index(legal_snapshots, [("expires_at", 1)], name="expires_at_1", expireAfterSeconds=0)

    legal_timeline = db["vertical_legal_matter_timeline"]
    await legal_timeline.create_index("event_id", unique=True)
    await legal_timeline.create_index([("business_id", 1), ("matter_id", 1), ("event_date", 1)])

    legal_actions = db["vertical_legal_action_ledger"]
    await legal_actions.create_index("action_id", unique=True)
    await legal_actions.create_index([("business_id", 1), ("matter_id", 1), ("status", 1)])
    await legal_actions.create_index([("business_id", 1), ("matter_id", 1), ("review_status", 1)])

    legal_changes = db["vertical_legal_change_signals"]
    await legal_changes.create_index("change_id", unique=True)
    await legal_changes.create_index([("business_id", 1), ("matter_id", 1), ("detected_at", -1)])
    await legal_changes.create_index([("business_id", 1), ("matter_id", 1), ("is_new_since_last_review", 1)])

    legal_readiness = db["vertical_legal_readiness_packets"]
    await legal_readiness.create_index("packet_id", unique=True)
    await legal_readiness.create_index([("business_id", 1), ("matter_id", 1), ("generated_at", -1)])
    await legal_readiness.create_index([("business_id", 1), ("matter_id", 1), ("status", 1)])
    await _create_or_replace_index(legal_readiness, [("expires_at", 1)], name="expires_at_1", expireAfterSeconds=0)

    legal_ai_extraction_runs = db["vertical_legal_ai_extraction_runs"]
    try:
        for index_name, index_spec in (await legal_ai_extraction_runs.index_information()).items():
            if index_spec.get("key") == [("idempotency_key", 1)] and index_spec.get("unique"):
                await legal_ai_extraction_runs.drop_index(index_name)
                print("   ℹ️  dropped legacy global legal extraction idempotency index")
    except Exception as exc:
        print(f"   ⚠️  could not inspect/drop legacy extraction idempotency index: {exc}")
    await legal_ai_extraction_runs.create_index(
        [("business_id", 1), ("idempotency_key", 1)],
        unique=True,
        name="business_id_1_idempotency_key_1",
    )
    await legal_ai_extraction_runs.create_index([("business_id", 1), ("matter_id", 1), ("status", 1)])
    await legal_ai_extraction_runs.create_index([("business_id", 1), ("created_at", -1)])
    await legal_ai_extraction_runs.create_index(
        [
            ("business_id", 1),
            ("matter_id", 1),
            ("tool_slug", 1),
            ("document_scope_key", 1),
            ("started_at", -1),
        ]
    )
    await _create_or_replace_index(
        legal_ai_extraction_runs,
        [("expires_at", 1)],
        name="expires_at_1",
        expireAfterSeconds=0,
    )

    legal_ai_summaries = db["vertical_legal_matter_ai_summaries"]
    await _create_or_replace_index(
        legal_ai_summaries,
        [("business_id", 1), ("matter_id", 1), ("summary_input_hash", 1)],
        name="idx_legal_summary_input_hash",
        unique=True,
    )
    await _create_or_replace_index(
        legal_ai_summaries,
        [("business_id", 1), ("summary_id", 1)],
        name="idx_legal_summary_id",
        unique=True,
    )
    await legal_ai_summaries.create_index(
        [("business_id", 1), ("matter_id", 1), ("summary_source_hash", 1), ("status", 1)]
    )
    await legal_ai_summaries.create_index(
        [("business_id", 1), ("matter_id", 1), ("generation_mode", 1), ("status", 1), ("completed_at", -1)]
    )
    await legal_ai_summaries.create_index([("business_id", 1), ("matter_id", 1), ("status", 1)])
    await legal_ai_summaries.create_index([("business_id", 1), ("matter_id", 1), ("updated_at", -1)])

    legal_source_ledger = db["vertical_legal_matter_source_ledger"]
    await legal_source_ledger.create_index([("business_id", 1), ("matter_id", 1), ("linked_at", -1)])
    await _create_or_replace_index(
        legal_source_ledger,
        [("business_id", 1), ("matter_id", 1), ("source_type", 1), ("source_id", 1)],
        name="idx_legal_source_ledger_identity",
        unique=True,
    )
    await legal_source_ledger.create_index([("business_id", 1), ("matter_id", 1), ("updated_at", -1)])

    legal_intelligence_rules = db["vertical_legal_intelligence_rules"]
    await _create_or_replace_index(
        legal_intelligence_rules,
        [("rule_id", 1)],
        name="idx_legal_intelligence_rule_id",
        unique=True,
    )
    await legal_intelligence_rules.create_index([("status", 1), ("disabled", 1)])
    await legal_intelligence_rules.create_index([("updated_at", -1)])

    legal_intelligence_observations = db["vertical_legal_intelligence_observations"]
    await legal_intelligence_observations.create_index([("business_id", 1), ("matter_id", 1), ("created_at", -1)])
    await legal_intelligence_observations.create_index([("summary_id", 1), ("workflow", 1)])
    await legal_intelligence_observations.create_index([("review_status", 1), ("created_at", -1)])
    await legal_intelligence_observations.create_index([("judge_verdict", 1), ("created_at", -1)])
    await legal_intelligence_observations.create_index([("rule_hits.rule_id", 1), ("created_at", -1)])

    legal_judge_jobs = db["vertical_legal_intelligence_judge_jobs"]
    await _create_or_replace_index(
        legal_judge_jobs,
        [("job_id", 1)],
        name="idx_legal_intelligence_judge_job_id",
        unique=True,
    )
    await legal_judge_jobs.create_index([("summary_id", 1), ("status", 1)])
    await legal_judge_jobs.create_index([("status", 1), ("queued_at", 1)])
    await legal_judge_jobs.create_index([("business_id", 1), ("matter_id", 1), ("queued_at", -1)])
    await _create_or_replace_index(legal_judge_jobs, [("expires_at", 1)], name="expires_at_1", expireAfterSeconds=0)
    await _create_or_replace_index(
        legal_judge_jobs,
        [("judge_dedupe_key", 1)],
        name="idx_legal_intelligence_judge_jobs_active_dedupe",
        unique=True,
        partialFilterExpression={"judge_dedupe_key": {"$type": "string"}},
    )
    print("   ✅ legal vertical indexes created")

    # =========================================================================
    # BUSINESS MODE COLLECTIONS
    # =========================================================================
    print("\n📁 Setting up billing entitlements collection indexes...")
    plan_configs = db["plan_configs"]
    await plan_configs.create_index([("plan_code", 1)], unique=True)
    await plan_configs.create_index([("is_active", 1), ("sort_order", 1)])

    subscriptions = db["subscriptions"]
    await subscriptions.create_index([("business_id", 1)], unique=True)
    await subscriptions.create_index([("business_id", 1), ("status", 1)])

    access_grants = db["access_grants"]
    await access_grants.create_index([("grant_id", 1)], unique=True)
    await access_grants.create_index([("business_id", 1), ("expires_at", 1)])
    await access_grants.create_index([("business_id", 1), ("granted_to_user_id", 1)])

    usage_events = db["usage_events"]
    await usage_events.create_index([("business_id", 1), ("action_key", 1), ("cycle_key", 1)])
    await usage_events.create_index([("business_id", 1), ("occurred_at", -1)])
    await _create_or_replace_index(
        usage_events,
        [("usage_idempotency_key", 1)],
        name="usage_idempotency_key_1",
        unique=True,
        partialFilterExpression={"usage_idempotency_key": {"$exists": True}},
    )

    usage_summaries = db["usage_summaries"]
    await usage_summaries.create_index([("business_id", 1), ("cycle_key", 1)], unique=True)

    resource_counts = db["billing_resource_counts"]
    await resource_counts.create_index([("business_id", 1), ("resource", 1)], unique=True)
    await resource_counts.create_index([("expires_at", 1)])

    resource_events = db["billing_resource_count_events"]
    await resource_events.create_index([("idempotency_key", 1)], unique=True)
    await resource_events.create_index([("business_id", 1), ("resource", 1), ("created_at", -1)])

    rate_limit_windows = db["rate_limit_windows"]
    await rate_limit_windows.create_index([("window_key", 1)], unique=True)
    await rate_limit_windows.create_index([("expires_at", 1)], expireAfterSeconds=0)
    await rate_limit_windows.create_index([("business_id", 1), ("scope", 1), ("window_start", -1)])

    checkout_intents = db["checkout_intents"]
    await checkout_intents.create_index([("idempotency_key", 1), ("is_test", 1)], unique=True)
    await checkout_intents.create_index([("business_id", 1), ("status", 1), ("created_at", -1)])
    await checkout_intents.create_index(
        [("business_id", 1), ("plan_code", 1), ("billing_cycle", 1), ("is_test", 1), ("status", 1), ("created_at", -1)]
    )
    await checkout_intents.create_index([("provider_order_id", 1), ("is_test", 1)])
    await checkout_intents.create_index([("provider_subscription_id", 1), ("is_test", 1)])
    await checkout_intents.create_index([("expires_at", 1)])

    payment_records = db["payment_records"]
    await payment_records.create_index(
        [("provider_payment_id", 1), ("is_test", 1)],
        unique=True,
        partialFilterExpression={"provider_payment_id": {"$type": "string"}},
    )
    await payment_records.create_index([("business_id", 1), ("created_at", -1)])
    await payment_records.create_index([("provider_order_id", 1), ("is_test", 1)])
    await payment_records.create_index([("provider_subscription_id", 1), ("is_test", 1)])
    await payment_records.create_index([("status", 1), ("created_at", -1)])

    billing_profiles = db["billing_profiles"]
    await billing_profiles.create_index([("business_id", 1)], unique=True)

    invoice_records = db["invoice_records"]
    await _create_or_replace_index(invoice_records, [("invoice_id", 1)], unique=True)
    await _create_or_replace_index(invoice_records, [("business_id", 1), ("issued_at", -1)])
    await _create_or_replace_index(invoice_records, [("payment_id", 1)], unique=True)

    webhook_events = db["webhook_event_records"]
    await webhook_events.create_index([("provider_event_id", 1), ("is_test", 1)], unique=True)
    await webhook_events.create_index([("status", 1), ("received_at", -1)])
    await webhook_events.create_index([("provider_order_id", 1), ("is_test", 1)])
    await webhook_events.create_index([("provider_payment_id", 1), ("is_test", 1)])
    await webhook_events.create_index([("provider_subscription_id", 1), ("is_test", 1)])

    plan_change_requests = db["plan_change_requests"]
    await plan_change_requests.create_index([("plan_change_request_id", 1)], unique=True)
    await plan_change_requests.create_index([("business_id", 1), ("status", 1), ("requested_at", -1)])
    await plan_change_requests.create_index([("business_id", 1), ("request_type", 1), ("status", 1)])
    await plan_change_requests.create_index([("effective_at", 1)])

    enterprise_inquiries = db["enterprise_inquiries"]
    await enterprise_inquiries.create_index([("enterprise_inquiry_id", 1)], unique=True)
    await enterprise_inquiries.create_index([("business_id", 1), ("created_at", -1)])
    await enterprise_inquiries.create_index([("status", 1), ("created_at", -1)])
    await enterprise_inquiries.create_index([("work_email", 1), ("created_at", -1)])
    print("   ✅ billing entitlements indexes created")

    # =========================================================================
    # SUMMARY
    # =========================================================================
    print("\n" + "=" * 60)
    print("📊 BUSINESS-SERVICE INDEX SETUP COMPLETE")
    print("=" * 60)

    collections = await db.list_collection_names()
    print(f"\nCollections in {database_name}: {len(collections)}")
    for coll in sorted(collections):
        count = await db[coll].count_documents({})
        print(f"   • {coll}: {count} documents")

    client.close()
    print("\n✅ Setup complete!")


if __name__ == "__main__":
    asyncio.run(setup_indexes())
