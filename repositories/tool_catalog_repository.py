"""Read-only repository for the MCP-owned tool catalog.

The Business Service displays system and business custom tools, but the runtime
tool collection is owned by MCP Server. Keeping query shapes here prevents the
route-facing catalog service from knowing about MongoDB collection details.
"""

from __future__ import annotations

from typing import Any

from pymongo.collection import Collection
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

_MCP_DATABASE = "mcp-server"
_TOOLS_COLLECTION = "tools"


class ToolCatalogRepository:
    """Read-only access to the shared `mcp-server.tools` catalog collection."""

    def __init__(self, mongodb: MongoDBAdapter):
        self._collection: Collection = mongodb.client[_MCP_DATABASE][_TOOLS_COLLECTION]

    def list_system_tools(
        self,
        *,
        user_vertical: str,
        category: str | None = None,
        include_disabled: bool = False,
    ) -> list[dict[str, Any]]:
        """Return system tools visible to a user vertical."""
        query: dict[str, Any] = {"created_by": "system"}
        if not include_disabled:
            query["enabled"] = True
        if category:
            query["category"] = category
        query["$or"] = [{"vertical": user_vertical}, {"vertical": "all"}]
        return list(self._collection.find(query).sort("display_order", 1))

    def list_business_visible_tools(
        self,
        *,
        business_id: str,
        business_domain: str,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return enabled system tools plus custom tools owned by one business."""
        query: dict[str, Any] = {"enabled": True}
        if category:
            query["category"] = category
        query["$or"] = [
            {"created_by": "system", "vertical": {"$in": [business_domain, "all"]}},
            {"business_id": business_id, "created_by": {"$ne": "system"}},
        ]
        return list(self._collection.find(query).sort("display_order", 1))

    def find_system_tool(self, tool_slug: str) -> dict[str, Any] | None:
        """Return one enabled system tool by slug."""
        return self._collection.find_one(
            {"slug": tool_slug, "enabled": True, "created_by": "system"}
        )

    def find_business_visible_tool(
        self,
        *,
        tool_slug: str,
        business_id: str,
        business_domain: str,
    ) -> dict[str, Any] | None:
        """Return one enabled system or business-owned custom tool by slug."""
        return self._collection.find_one(
            {
                "slug": tool_slug,
                "enabled": True,
                "$or": [
                    {
                        "created_by": "system",
                        "vertical": {"$in": [business_domain, "all"]},
                    },
                    {"business_id": business_id, "created_by": {"$ne": "system"}},
                ],
            }
        )

    def list_enabled_categories(self) -> list[str]:
        """Return enabled catalog categories."""
        return list(self._collection.distinct("category", {"enabled": True}))

