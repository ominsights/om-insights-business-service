"""
Custom Tool Service.

Manages user-created AI tools in the `mcp-server.tools` collection.
Custom tools use the EXACT same schema as system tools — the only
differences:
  • `created_by` = user_id  (system tools have "system")
  • `business_id` = scoping field for visibility

Custom tools start with `enabled: False` — user must explicitly
enable them from the AI Tools panel before they appear in Ask AI.
"""

import re
from datetime import datetime, timezone
from typing import Optional

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from exceptions import CustomToolLimitExceededException, CustomToolNameConflictException

logger = StructuredLogger.get_logger("business-service")

# Default icon mapping by category
CATEGORY_ICONS = {
    "search": "search",
    "analysis": "bar-chart",
    "generation": "edit",
    "lookup": "book-open",
    "info": "info",
}


class CustomToolService:
    """CRUD operations for user-created AI tools."""

    def __init__(self, mongodb_client: MongoDBAdapter, max_tools: int = 5):
        self._mongodb = mongodb_client
        self._max_tools = max_tools
        # Tools live in the mcp-server database (same collection as system tools)
        self._mcp_db = mongodb_client.client["mcp-server"]
        self._tools_col = self._mcp_db["tools"]

    # ── Helpers ────────────────────────────────────────────────────────

    @staticmethod
    def _slugify(name: str) -> str:
        """Convert a tool name to a URL-safe slug."""
        slug = name.lower().strip()
        slug = re.sub(r"[^a-z0-9\s_-]", "", slug)
        slug = re.sub(r"[\s_-]+", "_", slug)
        return slug[:60]  # cap length

    def _count_tools(self, business_id: str) -> int:
        """Count custom tools for a business."""
        return self._tools_col.count_documents({
            "business_id": business_id,
            "created_by": {"$ne": "system"},
        })

    def _build_tool_doc(
        self,
        business_id: str,
        user_id: str,
        vertical: str,
        data: dict,
    ) -> dict:
        """
        Build a full tool document using the EXACT same schema as system tools.
        """
        slug = self._slugify(data["name"])
        now = datetime.now(timezone.utc)
        icon = data.get("icon") or CATEGORY_ICONS.get(data["category"], "tool")

        return {
            "_id": f"custom_{business_id}_{slug}",
            "name": data["name"],
            "slug": f"custom_{slug}",
            "description": data["description"],
            "short_description": data["short_description"],
            "version": "1.0.0",
            "vertical": vertical,
            "category": data["category"],
            "tier": "free",
            "tags": data.get("tags", [])[:10],
            "usage_examples": data.get("usage_examples", [])[:5],
            "selection_hint": data.get("selection_hint", ""),
            "similar_tools_note": "",
            "icon": icon,
            "display_order": 100,
            "is_featured": False,
            "input_schema": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Your question or request",
                    },
                    "document_id": {
                        "type": "string",
                        "description": "Optional document ID to scope analysis to a specific document",
                    },
                },
                "required": ["query"],
            },
            "implementation": {
                "type": "template",
                "handler": None,
                "prompt_template": data["prompt_template"],
                "model": data.get("model", "gpt-4.1-mini"),
                "max_tokens": max(500, min(data.get("max_tokens", 4000), 8000)),
                "temperature": max(0.0, min(data.get("temperature", 0.3), 1.0)),
                "system_prompt": data.get("system_prompt", ""),
            },
            "enabled": False,  # starts disabled — user must toggle ON
            "deprecated": False,
            "analytics": {
                "total_executions": 0,
                "executions_this_month": 0,
                "success_rate": 1.0,
                "avg_latency_ms": 0,
                "last_executed_at": None,
            },
            "created_at": now,
            "updated_at": now,
            "created_by": user_id,
            "business_id": business_id,
        }

    @staticmethod
    def _doc_to_response(doc: dict) -> dict:
        """Convert a MongoDB tool document to an API response dict."""
        return {
            "tool_id": doc.get("_id", ""),
            "name": doc.get("name", ""),
            "slug": doc.get("slug", ""),
            "description": doc.get("description", ""),
            "short_description": doc.get("short_description", ""),
            "version": doc.get("version", "1.0.0"),
            "vertical": doc.get("vertical", "all"),
            "category": doc.get("category", ""),
            "tier": doc.get("tier", "free"),
            "tags": doc.get("tags", []),
            "usage_examples": doc.get("usage_examples", []),
            "selection_hint": doc.get("selection_hint", ""),
            "icon": doc.get("icon", "tool"),
            "display_order": doc.get("display_order", 100),
            "is_featured": doc.get("is_featured", False),
            "input_schema": doc.get("input_schema", {}),
            "implementation": {
                "type": doc.get("implementation", {}).get("type", "template"),
                "prompt_template": doc.get("implementation", {}).get("prompt_template", ""),
                "model": doc.get("implementation", {}).get("model", "gpt-4.1-mini"),
                "max_tokens": doc.get("implementation", {}).get("max_tokens", 4000),
                "temperature": doc.get("implementation", {}).get("temperature", 0.3),
                "system_prompt": doc.get("implementation", {}).get("system_prompt", ""),
            },
            "enabled": doc.get("enabled", False),
            "analytics": doc.get("analytics", {}),
            "created_at": doc.get("created_at"),
            "updated_at": doc.get("updated_at"),
            "created_by": doc.get("created_by", ""),
            "business_id": doc.get("business_id", ""),
            "source": "custom" if doc.get("created_by") != "system" else "system",
        }

    # ── CRUD ───────────────────────────────────────────────────────────

    def create_tool(
        self,
        business_id: str,
        user_id: str,
        vertical: str,
        data: dict,
    ) -> dict:
        """Create a custom tool. Returns the new tool dict."""
        # Enforce limit
        count = self._count_tools(business_id)
        if count >= self._max_tools:
            raise CustomToolLimitExceededException(
                business_id=business_id,
                max_tools=self._max_tools,
            )

        # Check slug uniqueness within the business
        slug = self._slugify(data["name"])
        tool_id = f"custom_{business_id}_{slug}"
        if self._tools_col.find_one({"_id": tool_id}):
            raise CustomToolNameConflictException(
                business_id=business_id,
                tool_name=data["name"],
            )

        doc = self._build_tool_doc(business_id, user_id, vertical, data)
        self._tools_col.insert_one(doc)

        logger.info(
            "Custom tool created",
            business_id=business_id,
            user_id=user_id,
            tool_id=doc["_id"],
            tool_name=doc["name"],
        )

        return self._doc_to_response(doc)

    def list_tools(self, business_id: str) -> list[dict]:
        """List all custom tools for a business."""
        cursor = self._tools_col.find({
            "business_id": business_id,
            "created_by": {"$ne": "system"},
        }).sort("created_at", -1)

        return [self._doc_to_response(doc) for doc in cursor]

    def get_tool(self, tool_id: str, business_id: str) -> Optional[dict]:
        """Get a single custom tool with ownership check."""
        doc = self._tools_col.find_one({
            "_id": tool_id,
            "business_id": business_id,
        })
        return self._doc_to_response(doc) if doc else None

    def update_tool(self, tool_id: str, business_id: str, data: dict) -> Optional[dict]:
        """Update a custom tool. Returns updated tool or None if not found."""
        # Verify ownership and that it's a custom tool
        existing = self._tools_col.find_one({
            "_id": tool_id,
            "business_id": business_id,
            "created_by": {"$ne": "system"},
        })
        if not existing:
            return None

        # Build update fields — only update what was provided
        update_fields: dict = {"updated_at": datetime.now(timezone.utc)}

        # About Your Tool fields
        for field in ["name", "description", "short_description", "category",
                      "tags", "icon", "usage_examples", "selection_hint"]:
            if field in data and data[field] is not None:
                update_fields[field] = data[field]

        # Clamp list sizes
        if "tags" in update_fields:
            update_fields["tags"] = update_fields["tags"][:10]
        if "usage_examples" in update_fields:
            update_fields["usage_examples"] = update_fields["usage_examples"][:5]

        # AI Configuration fields
        if "prompt_template" in data and data["prompt_template"]:
            update_fields["implementation.prompt_template"] = data["prompt_template"]
        if "system_prompt" in data and data["system_prompt"] is not None:
            update_fields["implementation.system_prompt"] = data["system_prompt"]
        if "model" in data and data["model"]:
            update_fields["implementation.model"] = data["model"]
        if "temperature" in data and data["temperature"] is not None:
            update_fields["implementation.temperature"] = max(0.0, min(data["temperature"], 1.0))
        if "max_tokens" in data and data["max_tokens"] is not None:
            update_fields["implementation.max_tokens"] = max(500, min(data["max_tokens"], 8000))

        # Update icon if category changed and no custom icon
        if "category" in update_fields and "icon" not in update_fields:
            update_fields["icon"] = CATEGORY_ICONS.get(update_fields["category"], existing.get("icon", "tool"))

        self._tools_col.update_one(
            {"_id": tool_id},
            {"$set": update_fields},
        )

        return self.get_tool(tool_id, business_id)

    def delete_tool(self, tool_id: str, business_id: str) -> bool:
        """Delete a custom tool. Returns True if deleted."""
        result = self._tools_col.delete_one({
            "_id": tool_id,
            "business_id": business_id,
            "created_by": {"$ne": "system"},  # safety: never delete system tools
        })

        if result.deleted_count > 0:
            logger.info(
                "Custom tool deleted",
                business_id=business_id,
                tool_id=tool_id,
            )
            return True
        return False

    def toggle_tool(self, tool_id: str, business_id: str) -> Optional[dict]:
        """Toggle a custom tool's enabled state. Returns updated tool."""
        doc = self._tools_col.find_one({
            "_id": tool_id,
            "business_id": business_id,
        })
        if not doc:
            return None

        new_enabled = not doc.get("enabled", False)
        self._tools_col.update_one(
            {"_id": tool_id},
            {"$set": {
                "enabled": new_enabled,
                "updated_at": datetime.now(timezone.utc),
            }},
        )

        logger.info(
            "Custom tool toggled",
            business_id=business_id,
            tool_id=tool_id,
            enabled=new_enabled,
        )

        updated = self._tools_col.find_one({"_id": tool_id})
        return self._doc_to_response(updated) if updated else None
