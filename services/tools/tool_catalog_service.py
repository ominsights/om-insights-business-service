"""Business-facing tool catalog service.

The repository owns MCP MongoDB query shapes. This service owns the business
story: tier availability, custom-tool visibility, and response formatting for
the UI catalog.
"""

from __future__ import annotations

from typing import Any


class ToolCatalogService:
    """Formats tool catalog reads for authenticated Business Service users."""

    def __init__(self, tool_catalog_repo):
        self._repo = tool_catalog_repo

    def get_catalog(
        self,
        user_tier: str = "free",
        user_vertical: str = "all",
        category: str | None = None,
        include_disabled: bool = False,
    ) -> dict[str, Any]:
        """Return system tools visible to a tier/vertical."""
        tools = self._repo.list_system_tools(
            user_vertical=user_vertical,
            category=category,
            include_disabled=include_disabled,
        )
        formatted = [self._format_catalog_tool(tool, user_tier) for tool in tools]
        return self._catalog_response(formatted, tier_key="user_tier", tier=user_tier)

    def get_business_catalog(
        self,
        *,
        business_id: str,
        user_tier: str = "free",
        business_domain: str = "all",
        category: str | None = None,
    ) -> dict[str, Any]:
        """Return system tools plus this business's custom tools."""
        tools = self._repo.list_business_visible_tools(
            business_id=business_id,
            business_domain=business_domain,
            category=category,
        )
        formatted = [self._format_catalog_tool(tool, user_tier) for tool in tools]
        return {
            **self._catalog_response(
                formatted,
                tier_key="business_tier",
                tier=user_tier,
            ),
            "business_domain": business_domain,
        }

    def get_tool(
        self,
        tool_slug: str,
        user_tier: str = "free",
    ) -> dict[str, Any] | None:
        """Return one enabled system tool by slug."""
        tool = self._repo.find_system_tool(tool_slug)
        if not tool:
            return None
        return self._format_tool_details(tool, user_tier)

    def get_business_tool(
        self,
        *,
        tool_slug: str,
        business_id: str,
        user_tier: str = "free",
        business_domain: str = "all",
    ) -> dict[str, Any] | None:
        """Return one visible system or business-owned custom tool."""
        tool = self._repo.find_business_visible_tool(
            tool_slug=tool_slug,
            business_id=business_id,
            business_domain=business_domain,
        )
        if not tool:
            return None
        return self._format_tool_details(tool, user_tier)

    def get_categories(self) -> list[str]:
        """Return enabled tool categories."""
        return self._repo.list_enabled_categories()

    def _catalog_response(
        self,
        tools: list[dict[str, Any]],
        *,
        tier_key: str,
        tier: str,
    ) -> dict[str, Any]:
        available_count = sum(1 for tool in tools if tool["available"])
        return {
            "tools": tools,
            tier_key: tier,
            "total_available": available_count,
            "total_locked": len(tools) - available_count,
        }

    def _is_tier_available(self, tool_tier: str, user_tier: str) -> bool:
        """Return whether a catalog tier is available to the current plan tier."""
        tier_hierarchy = {
            "free": ["free"],
            "pro": ["free", "pro"],
            "professional": ["free", "pro"],
            "chambers": ["free", "pro"],
            "enterprise": ["free", "pro", "enterprise"],
        }
        return tool_tier in tier_hierarchy.get(user_tier, ["free"])

    def _format_catalog_tool(
        self,
        tool: dict[str, Any],
        user_tier: str,
    ) -> dict[str, Any]:
        is_custom = tool.get("created_by") != "system"
        tool_tier = tool.get("tier", "free")
        is_available = is_custom or self._is_tier_available(tool_tier, user_tier)
        return {
            "tool_id": tool.get("_id", ""),
            "name": tool.get("name", ""),
            "slug": tool.get("slug", ""),
            "description": tool.get("description", ""),
            "short_description": tool.get("short_description", ""),
            "category": tool.get("category", ""),
            "tier": tool_tier,
            "icon": tool.get("icon", "tool"),
            "is_featured": tool.get("is_featured", False),
            "available": is_available,
            "enabled": tool.get("enabled", True),
            "tags": tool.get("tags", []),
            "source": "custom" if is_custom else "system",
            "requires_document": self._requires_document(tool),
            "contract_role": tool.get("contract_role", "producer"),
            "selection_visibility": tool.get("selection_visibility", "auto_selectable"),
            "side_effect": tool.get("side_effect"),
            "implementation_type": tool.get(
                "implementation_type",
                tool.get("implementation", {}).get("type"),
            ),
        }

    def _format_tool_details(
        self,
        tool: dict[str, Any],
        user_tier: str,
    ) -> dict[str, Any]:
        payload = self._format_catalog_tool(tool, user_tier)
        payload.update(
            {
                "input_schema": tool.get("input_schema", {}),
                "output_schema": tool.get("output_schema", {}),
                "use_document_context": tool.get(
                    "use_document_context",
                    self._requires_document(tool),
                ),
                "input_contract": tool.get("input_contract", {}),
                "requires": tool.get("requires", []),
                "provides": tool.get("provides", []),
                "output_artifacts": tool.get("output_artifacts", {}),
                "timeout_class": tool.get("timeout_class", "standard"),
                "side_effect": tool.get("side_effect", "read"),
                "implementation_type": tool.get(
                    "implementation_type",
                    tool.get("implementation", {}).get("type", "native"),
                ),
                "analytics": {
                    "total_executions": tool.get("analytics", {}).get(
                        "total_executions",
                        0,
                    ),
                    "success_rate": tool.get("analytics", {}).get("success_rate", 0),
                    "avg_latency_ms": tool.get("analytics", {}).get(
                        "avg_latency_ms",
                        0,
                    ),
                },
            }
        )
        return payload

    def _requires_document(self, tool: dict[str, Any]) -> bool:
        if "requires_document" in tool:
            return bool(tool.get("requires_document"))
        requires = tool.get("requires") or []
        provides = tool.get("provides") or []
        if bool(tool.get("use_document_context")) or "evidence_chunks" in requires:
            return True
        if "evidence_chunks" in provides:
            return True
        accepted_context = (tool.get("input_contract") or {}).get(
            "accepted_context",
            {},
        )
        evidence_contract = (
            accepted_context.get("evidence_chunks")
            if isinstance(accepted_context, dict)
            else None
        )
        if isinstance(evidence_contract, dict):
            mode = str(
                evidence_contract.get("mode")
                or evidence_contract.get("requirement")
                or ""
            ).lower()
            return mode in {"required", "always_required"}
        return False
