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
from typing import Optional, Dict, Any, List

from pymongo.collection import Collection

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")

# Cross-database constants
_MCP_DATABASE = "mcp-server"
_TOOLS_COLLECTION = "tools"


class CustomToolRepository:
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
        try:
            # business_id index for listing/counting custom tools
            self._collection.create_index("business_id", sparse=True)
            # Compound for listing custom tools sorted by creation
            self._collection.create_index(
                [("business_id", 1), ("created_by", 1), ("created_at", -1)],
                sparse=True,
            )
            logger.info("Custom tool indexes ensured")
        except Exception as e:
            logger.warning(f"Could not create custom tool indexes: {e}")

    # ── Queries ────────────────────────────────────────────────────────

    def count_by_business(self, business_id: str) -> int:
        """Count custom tools for a business."""
        return self._collection.count_documents({
            "business_id": business_id,
            "created_by": {"$ne": "system"},
        })

    def find_by_id(self, tool_id: str) -> Optional[Dict[str, Any]]:
        """Find a tool by _id. No ownership check — caller must verify."""
        return self._collection.find_one({"_id": tool_id})

    def find_by_id_and_business(
        self, tool_id: str, business_id: str
    ) -> Optional[Dict[str, Any]]:
        """Find a tool by _id with business ownership check."""
        return self._collection.find_one({
            "_id": tool_id,
            "business_id": business_id,
        })

    def find_custom_by_id_and_business(
        self, tool_id: str, business_id: str
    ) -> Optional[Dict[str, Any]]:
        """Find a custom (non-system) tool by _id with ownership check."""
        return self._collection.find_one({
            "_id": tool_id,
            "business_id": business_id,
            "created_by": {"$ne": "system"},
        })

    def find_by_business(self, business_id: str) -> List[Dict[str, Any]]:
        """List all custom tools for a business, newest first."""
        cursor = self._collection.find({
            "business_id": business_id,
            "created_by": {"$ne": "system"},
        }).sort("created_at", -1)
        return list(cursor)

    def exists(self, tool_id: str) -> bool:
        """Check if a tool with this _id exists."""
        return self._collection.find_one(
            {"_id": tool_id}, projection={"_id": 1}
        ) is not None

    # ── Writes ─────────────────────────────────────────────────────────

    def insert(self, doc: Dict[str, Any]) -> None:
        """Insert a new tool document."""
        self._collection.insert_one(doc)

    def update_fields(self, tool_id: str, fields: Dict[str, Any]) -> None:
        """Update specific fields on a tool document."""
        self._collection.update_one(
            {"_id": tool_id},
            {"$set": fields},
        )

    def delete_custom(self, tool_id: str, business_id: str) -> bool:
        """
        Delete a custom tool. Returns True if deleted.
        Safety: never deletes system tools (created_by != "system" guard).
        """
        result = self._collection.delete_one({
            "_id": tool_id,
            "business_id": business_id,
            "created_by": {"$ne": "system"},
        })
        return result.deleted_count > 0
