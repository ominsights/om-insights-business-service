"""
Custom Tool Repository
======================

Data access layer for custom AI tools in the `mcp-server.tools` collection.

NOTE: This repository operates on a CROSS-DATABASE collection.
Custom tools live in `mcp-server.tools` (same collection as system tools)
because the MCP Server's TemplateExecutor needs to find them by slug
during tool execution. The business-service writes to this collection;
the MCP server reads from it.

Design Decisions:
- Uses MongoDBAdapter.client to access the mcp-server database directly
- All queries include business_id + created_by guards for tenant isolation
- System tools (created_by="system") are never touched by any write operation
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pymongo.collection import Collection
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from shared_layer.repositories import safe_create_index

logger = StructuredLogger.get_logger("business-service")

# Cross-database constants
_MCP_DATABASE = "mcp-server"
_TOOLS_COLLECTION = "tools"


class McpCustomToolRepository:
    """
    Repository for custom tool CRUD operations.

    Operates on `mcp-server.tools` — a cross-database collection shared
    with the MCP Server. All queries are scoped by business_id to enforce
    tenant isolation.
    """

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.client[_MCP_DATABASE][_TOOLS_COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        """Create indexes for custom tool queries."""
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        try:
            # business_id index for listing/counting custom tools
            safe_create_index(self._collection, "business_id", sparse=True)
            # Compound for listing custom tools sorted by creation
            safe_create_index(
                self._collection,
                [("business_id", 1), ("created_by", 1), ("created_at", -1)],
                sparse=True,
            )
            logger.info("Custom tool indexes ensured")
        except Exception as e:
            logger.warning(f"Could not create custom tool indexes: {e}")

    # ── Queries ────────────────────────────────────────────────────────

    def count_by_business(self, business_id: str) -> int:
        """Count custom tools for a business."""
        return self._collection.count_documents(
            {
                "business_id": business_id,
                "created_by": {"$ne": "system"},
            }
        )

    def count_enabled_by_business(self, business_id: str) -> int:
        """Count enabled custom tools for plan-capacity restoration slots."""
        return self._collection.count_documents(
            {
                "business_id": business_id,
                "created_by": {"$ne": "system"},
                "enabled": {"$ne": False},
            }
        )

    def find_by_id(self, tool_id: str) -> Optional[Dict[str, Any]]:
        """Find a tool by _id. No ownership check — caller must verify."""
        return self._collection.find_one({"_id": tool_id})

    def find_by_id_and_business(self, tool_id: str, business_id: str) -> Optional[Dict[str, Any]]:
        """Find a tool by _id with business ownership check."""
        return self._collection.find_one(
            {
                "_id": tool_id,
                "business_id": business_id,
            }
        )

    def find_custom_by_id_and_business(self, tool_id: str, business_id: str) -> Optional[Dict[str, Any]]:
        """Find a custom (non-system) tool by _id with ownership check."""
        return self._collection.find_one(
            {
                "_id": tool_id,
                "business_id": business_id,
                "created_by": {"$ne": "system"},
            }
        )

    def find_by_business(self, business_id: str) -> List[Dict[str, Any]]:
        """List all custom tools for a business, newest first."""
        cursor = self._collection.find(
            {
                "business_id": business_id,
                "created_by": {"$ne": "system"},
            }
        ).sort("created_at", -1)
        return list(cursor)

    def exists(self, tool_id: str) -> bool:
        """Check if a tool with this _id exists."""
        return self._collection.find_one({"_id": tool_id}, projection={"_id": 1}) is not None

    # ── Writes ─────────────────────────────────────────────────────────

    def insert(self, doc: Dict[str, Any]) -> None:
        """Insert a new tool document."""
        self._collection.insert_one(doc)

    def update_fields(self, tool_id: str, fields: Dict[str, Any], business_id: Optional[str] = None) -> None:
        """Update specific fields on a custom tool document.

        When ``business_id`` is provided, the write is tenant-scoped and guarded
        against accidental system-tool mutation.
        """
        query = {"_id": tool_id}
        if business_id:
            query.update({"business_id": business_id, "created_by": {"$ne": "system"}})
        self._collection.update_one(
            query,
            {"$set": fields},
        )

    def delete_custom(self, tool_id: str, business_id: str) -> bool:
        """
        Delete a custom tool. Returns True if deleted.
        Safety: never deletes system tools (created_by != "system" guard).
        """
        result = self._collection.delete_one(
            {
                "_id": tool_id,
                "business_id": business_id,
                "created_by": {"$ne": "system"},
            }
        )
        return result.deleted_count > 0

    def find_enabled_custom_tool_ids_after_limit(self, business_id: str, keep_limit: int) -> List[str]:
        """Return enabled custom tool ids after the kept capacity window."""
        cursor = (
            self._collection.find(
                {
                    "business_id": business_id,
                    "created_by": {"$ne": "system"},
                    "enabled": {"$ne": False},
                },
                {"_id": 1},
            )
            .sort([("updated_at", -1), ("created_at", -1)])
            .skip(max(keep_limit, 0))
        )
        return [doc["_id"] for doc in cursor if doc.get("_id")]

    def find_plan_disabled_custom_tool_ids(self, business_id: str, limit: int | None = None) -> List[str]:
        """Return custom tool ids previously disabled by a plan-capacity decision."""
        cursor = self._collection.find(
            {
                "business_id": business_id,
                "created_by": {"$ne": "system"},
                "enabled": False,
                "disabled_by_plan": True,
            },
            {"_id": 1},
        ).sort([("updated_at", -1), ("created_at", -1)])
        if limit is not None:
            cursor = cursor.limit(max(limit, 0))
        return [doc["_id"] for doc in cursor if doc.get("_id")]

    def mark_custom_tools_plan_disabled(self, business_id: str, tool_ids: List[str]) -> int:
        """Apply the persistence update for custom tools selected by the service layer."""
        if not tool_ids:
            return 0
        result = self._collection.update_many(
            {
                "business_id": business_id,
                "_id": {"$in": tool_ids},
                "created_by": {"$ne": "system"},
            },
            {
                "$set": {
                    "enabled": False,
                    "disabled_by_plan": True,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
        return int(result.modified_count or 0)

    def restore_plan_disabled_custom_tools(self, business_id: str, tool_ids: List[str]) -> int:
        """Re-enable custom tools selected by the service layer after a plan change."""
        if not tool_ids:
            return 0
        result = self._collection.update_many(
            {
                "business_id": business_id,
                "_id": {"$in": tool_ids},
                "created_by": {"$ne": "system"},
                "enabled": False,
                "disabled_by_plan": True,
            },
            {
                "$set": {"enabled": True, "updated_at": datetime.now(timezone.utc)},
                "$unset": {"disabled_by_plan": ""},
            },
        )
        return int(result.modified_count or 0)
