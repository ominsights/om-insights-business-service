"""
Knowledge Base Repository
=========================

Data access layer for the `knowledge_base_entries` collection in
the business-service database.

Design Decisions:
  - Entries are scoped by business_id for strict tenant isolation
  - Inline content (≤ 2000 chars) stored in MongoDB, longer content in S3
  - Token counts are pre-computed and stored for budget allocation
  - Usage analytics (usage_count, last_used_at) are updated asynchronously
  - Resolution query is highly optimized with compound indexes

Architecture:
  Route → Service → Repository (this) → MongoDB (business-service.knowledge_base_entries)
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pymongo import ASCENDING, DESCENDING
from pymongo.collection import Collection
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from shared_layer.repositories import paginated_query, safe_create_index

logger = StructuredLogger.get_logger("business-service")

_COLLECTION_NAME = "knowledge_base_entries"

# Scope specificity order (higher = more specific) for sort tiebreaking
_SCOPE_SPECIFICITY = {
    "business": 0,
    "domain": 1,
    "subdomain": 2,
    "project": 3,
    "document_context": 4,
}


class KnowledgeBaseRepository:
    """
    Repository for Knowledge Base entry CRUD and resolution.

    All queries are scoped by business_id to enforce tenant isolation.
    The resolution query is the most performance-critical path — it's
    called by the Context Engine on every AI interaction.
    """

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[_COLLECTION_NAME]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        """Create indexes for KB queries."""
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        try:
            # Main resolution query
            safe_create_index(
                self._collection,
                [("business_id", ASCENDING), ("status", ASCENDING), ("scope", ASCENDING)],
                name="idx_resolution_main",
            )
            # Type-filtered listing
            safe_create_index(
                self._collection,
                [("business_id", ASCENDING), ("entry_type", ASCENDING), ("status", ASCENDING)],
                name="idx_by_type",
            )
            # Detector-triggered ambient resolution
            safe_create_index(
                self._collection,
                [
                    ("business_id", ASCENDING),
                    ("auto_apply", ASCENDING),
                    ("entry_type", ASCENDING),
                    ("status", ASCENDING),
                ],
                name="idx_auto_apply_type",
            )
            # Scope-specific lookup
            safe_create_index(
                self._collection,
                [("business_id", ASCENDING), ("scope", ASCENDING), ("scope_ref", ASCENDING)],
                name="idx_by_scope",
            )
            # Tool-specific resolution
            safe_create_index(
                self._collection,
                [("business_id", ASCENDING), ("applicable_tools", ASCENDING), ("status", ASCENDING)],
                name="idx_by_tools",
            )
            # Unique entry lookup
            safe_create_index(
                self._collection,
                [("entry_id", ASCENDING)],
                name="idx_entry_id",
                unique=True,
            )
            # Dedup check - strictly enforce unique content per business
            safe_create_index(
                self._collection,
                [("content_hash", ASCENDING), ("business_id", ASCENDING)],
                name="idx_content_hash",
                unique=True,
            )
            logger.info("Knowledge base indexes ensured")
        except Exception as e:
            logger.warning(f"Could not create KB indexes: {e}")

    # ══════════════════════════════════════════════════════════════════════
    # QUERIES
    # ══════════════════════════════════════════════════════════════════════

    def find_by_id(self, entry_id: str, business_id: str) -> Optional[Dict[str, Any]]:
        """Find a KB entry by entry_id with ownership check."""
        return self._collection.find_one(
            {
                "entry_id": entry_id,
                "business_id": business_id,
            }
        )

    def find_active_by_ids(self, business_id: str, entry_ids: List[str]) -> List[Dict[str, Any]]:
        """Find active KB entries by explicit user-selected ids."""
        if not entry_ids:
            return []
        clean_ids = list(dict.fromkeys([str(entry_id).strip() for entry_id in entry_ids if str(entry_id).strip()]))[:20]
        if not clean_ids:
            return []
        cursor = self._collection.find(
            {
                "business_id": business_id,
                "status": "active",
                "entry_id": {"$in": clean_ids},
            }
        )
        by_id = {doc.get("entry_id"): doc for doc in cursor}
        return [by_id[entry_id] for entry_id in clean_ids if entry_id in by_id]

    def find_by_business(
        self,
        business_id: str,
        entry_type: Optional[str] = None,
        scope: Optional[str] = None,
        is_active: Optional[bool] = None,
        tags: Optional[List[str]] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "updated_at",
        sort_order: str = "desc",
    ) -> Dict[str, Any]:
        """
        List KB entries for a business with filtering and pagination.

        Returns:
                Dict with items, total, page, page_size, total_pages
        """
        query: Dict[str, Any] = {"business_id": business_id}

        if entry_type:
            query["entry_type"] = entry_type
        if scope:
            query["scope"] = scope
        if is_active is not None:
            query["status"] = "active" if is_active else {"$ne": "active"}
        if tags:
            query["tags"] = {"$in": tags}
        if search:
            import re

            escaped = re.escape(search)
            query["$or"] = [
                {"title": {"$regex": escaped, "$options": "i"}},
                {"description": {"$regex": escaped, "$options": "i"}},
                {"tags": {"$regex": escaped, "$options": "i"}},
            ]

        # Sort
        sort_dir = DESCENDING if sort_order == "desc" else ASCENDING
        sort_field = (
            sort_by if sort_by in ("created_at", "updated_at", "priority", "usage_count", "title") else "updated_at"
        )
        items, total = paginated_query(
            self._collection,
            query,
            page=page,
            page_size=page_size,
            sort=[(sort_field, sort_dir)],
        )
        total_pages = (total + page_size - 1) // page_size

        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        }

    def find_active_for_context(
        self,
        business_id: str,
        domain: Optional[str] = None,
        subdomain: Optional[str] = None,
        project_id: Optional[str] = None,
        document_id: Optional[str] = None,
        active_tools: Optional[List[str]] = None,
        auto_apply_only: bool = False,
        entry_types: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Resolution query — find active KB entries matching the current context.

        This is the CRITICAL performance path, called by Context Engine on
        every AI interaction.

        Resolution logic:
          1. Always include business-scoped entries (scope = "business")
          2. Include domain entries if domain matches
          3. Include subdomain entries if subdomain matches
          4. Include project entries if project_id matches
          5. Include document entries if document_id matches
          6. Filter by applicable_tools (empty = applies to all)

        Results are sorted by scope specificity DESC, priority DESC.
        """
        # Build scope filter — match any applicable scope
        scope_conditions = [{"scope": "business"}]

        if domain:
            scope_conditions.append({"scope": "domain", "scope_ref": domain})
        if subdomain:
            scope_conditions.append({"scope": "subdomain", "scope_ref": subdomain})
        if project_id:
            scope_conditions.append({"scope": "project", "scope_ref": project_id})
        if document_id:
            scope_conditions.append({"scope": "document_context", "scope_ref": document_id})

        query: Dict[str, Any] = {
            "business_id": business_id,
            "status": "active",
            "$or": scope_conditions,
        }

        if auto_apply_only:
            query["auto_apply"] = True
        if entry_types:
            query["entry_type"] = {"$in": entry_types}

        # Tool filter: include entries with empty applicable_tools OR matching tools
        if active_tools:
            query["$and"] = [
                {"$or": scope_conditions},
                {
                    "$or": [
                        {"applicable_tools": {"$size": 0}},
                        {"applicable_tools": {"$in": active_tools}},
                    ]
                },
            ]
            # Remove the top-level $or since it's now inside $and
            del query["$or"]

        cursor = self._collection.find(query).sort(
            [
                ("priority", DESCENDING),
            ]
        )

        entries = list(cursor)

        # Python-side sort by scope specificity (stable, preserves priority order)
        entries.sort(
            key=lambda e: _SCOPE_SPECIFICITY.get(e.get("scope", "business"), 0),
            reverse=True,
        )

        return entries

    def find_by_content_hash(self, business_id: str, content_hash: str) -> Optional[Dict[str, Any]]:
        """Check if an entry with the same content already exists (dedup)."""
        return self._collection.find_one(
            {
                "business_id": business_id,
                "content_hash": content_hash,
            }
        )

    def count_by_business(self, business_id: str) -> int:
        """Count total KB entries for a business."""
        return self._collection.count_documents({"business_id": business_id})

    def count_active(self, business_id: str) -> int:
        """Count active KB entries that consume Billing Entitlements capacity."""
        return self._collection.count_documents(
            {
                "business_id": business_id,
                "status": "active",
                "is_active": {"$ne": False},
            }
        )

    def get_stats(self, business_id: str) -> Dict[str, Any]:
        """Get usage statistics for a business's KB entries."""
        pipeline = [
            {"$match": {"business_id": business_id}},
            {
                "$group": {
                    "_id": None,
                    "total_entries": {"$sum": 1},
                    "active_entries": {"$sum": {"$cond": [{"$eq": ["$status", "active"]}, 1, 0]}},
                    "total_usage_count": {"$sum": "$usage_count"},
                }
            },
        ]

        result = list(self._collection.aggregate(pipeline))
        summary = result[0] if result else {"total_entries": 0, "active_entries": 0, "total_usage_count": 0}
        summary.pop("_id", None)

        # Breakdown by type
        type_pipeline = [
            {"$match": {"business_id": business_id}},
            {"$group": {"_id": "$entry_type", "count": {"$sum": 1}}},
        ]
        by_type = {r["_id"]: r["count"] for r in self._collection.aggregate(type_pipeline)}

        # Breakdown by scope
        scope_pipeline = [
            {"$match": {"business_id": business_id}},
            {"$group": {"_id": "$scope", "count": {"$sum": 1}}},
        ]
        by_scope = {r["_id"]: r["count"] for r in self._collection.aggregate(scope_pipeline)}

        summary["by_type"] = by_type
        summary["by_scope"] = by_scope

        return summary

    # ══════════════════════════════════════════════════════════════════════
    # WRITES
    # ══════════════════════════════════════════════════════════════════════

    def insert(self, doc: Dict[str, Any]) -> None:
        """Insert a new KB entry document."""
        from pymongo.errors import DuplicateKeyError

        try:
            self._collection.insert_one(doc)
        except DuplicateKeyError as e:
            logger.warning("Caught DuplicateKeyError on KB insert", metadata={"error": str(e)})
            raise ValueError("An entry with identical content already exists.") from e

    def update_fields(self, entry_id: str, business_id: str, fields: Dict[str, Any]) -> bool:
        """
        Update specific fields on a KB entry.
        Returns True if an entry was matched and updated.
        """
        result = self._collection.update_one(
            {"entry_id": entry_id, "business_id": business_id},
            {"$set": fields},
        )
        return result.matched_count > 0

    def delete(self, entry_id: str, business_id: str) -> bool:
        """
        Delete a KB entry. Returns True if deleted.
        Always scoped by business_id for tenant isolation.
        """
        result = self._collection.delete_one(
            {
                "entry_id": entry_id,
                "business_id": business_id,
            }
        )
        return result.deleted_count > 0

    def find_active_entry_ids_after_limit(self, business_id: str, keep_limit: int) -> List[str]:
        """Return active entry ids after the kept capacity window."""
        cursor = (
            self._collection.find(
                {
                    "business_id": business_id,
                    "status": "active",
                    "is_active": {"$ne": False},
                },
                {"entry_id": 1},
            )
            .sort([("updated_at", -1)])
            .skip(max(keep_limit, 0))
        )
        return [doc["entry_id"] for doc in cursor if doc.get("entry_id")]

    def find_plan_disabled_entry_ids(self, business_id: str, limit: int | None = None) -> List[str]:
        """Return ids of entries previously disabled by a plan-capacity decision."""
        cursor = self._collection.find(
            {"business_id": business_id, "is_active": False, "disabled_by_plan": True},
            {"entry_id": 1},
        ).sort([("updated_at", -1)])
        if limit is not None:
            cursor = cursor.limit(max(limit, 0))
        return [doc["entry_id"] for doc in cursor if doc.get("entry_id")]

    def mark_entries_plan_disabled(self, business_id: str, entry_ids: List[str]) -> int:
        """Apply the persistence update for entries selected by the service layer."""
        if not entry_ids:
            return 0
        result = self._collection.update_many(
            {"business_id": business_id, "entry_id": {"$in": entry_ids}},
            {
                "$set": {
                    "is_active": False,
                    "status": "archived",
                    "disabled_by_plan": True,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
        return int(result.modified_count or 0)

    def restore_plan_disabled_entries(self, business_id: str, entry_ids: List[str]) -> int:
        """Restore entries selected by the service layer after a plan-capacity change."""
        if not entry_ids:
            return 0
        result = self._collection.update_many(
            {
                "business_id": business_id,
                "entry_id": {"$in": entry_ids},
                "is_active": False,
                "disabled_by_plan": True,
            },
            {
                "$set": {
                    "is_active": True,
                    "status": "active",
                    "updated_at": datetime.now(timezone.utc),
                },
                "$unset": {"disabled_by_plan": ""},
            },
        )
        return int(result.modified_count or 0)

    def increment_usage(self, entry_id: str) -> None:
        """Increment usage_count and update last_used_at. Fire-and-forget."""
        try:
            self._collection.update_one(
                {"entry_id": entry_id},
                {
                    "$inc": {"usage_count": 1},
                    "$set": {"last_used_at": datetime.now(timezone.utc)},
                },
            )
        except Exception as e:
            logger.warning(f"Failed to increment KB usage: {e}", entry_id=entry_id)

    def bulk_increment_usage(self, business_id: str, entry_ids: List[str]) -> None:
        """Increment usage for multiple entries. Fire-and-forget."""
        if not business_id or not entry_ids:
            return
        try:
            now = datetime.now(timezone.utc)
            self._collection.update_many(
                {"business_id": business_id, "entry_id": {"$in": entry_ids}},
                {
                    "$inc": {"usage_count": 1},
                    "$set": {"last_used_at": now},
                },
            )
        except Exception as e:
            logger.warning(f"Failed to bulk increment KB usage: {e}", count=len(entry_ids))
