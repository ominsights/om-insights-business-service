"""Tool control-plane ports.

These protocols isolate Business Service tool workflows from the current
`mcp-server.tools` direct database shortcut. The shortcut is still implemented
by repositories today, but services depend on this local contract so a future
MCP HTTP/event client can replace persistence without rewriting tool business
logic.
"""

from __future__ import annotations

from typing import Any, Protocol


class CustomToolRegistryPort(Protocol):
    """Published custom-tool registry capability used by tool services."""

    def count_by_business(self, business_id: str) -> int: ...

    def count_enabled_by_business(self, business_id: str) -> int: ...

    def find_by_id_and_business(self, tool_id: str, business_id: str) -> dict[str, Any] | None: ...

    def find_custom_by_id_and_business(self, tool_id: str, business_id: str) -> dict[str, Any] | None: ...

    def find_by_business(self, business_id: str) -> list[dict[str, Any]]: ...

    def exists(self, tool_id: str) -> bool: ...

    def insert(self, doc: dict[str, Any]) -> None: ...

    def update_fields(self, tool_id: str, fields: dict[str, Any], business_id: str | None = None) -> None: ...

    def delete_custom(self, tool_id: str, business_id: str) -> bool: ...

    def find_enabled_custom_tool_ids_after_limit(self, business_id: str, keep_limit: int) -> list[str]: ...

    def find_plan_disabled_custom_tool_ids(self, business_id: str, limit: int | None = None) -> list[str]: ...

    def mark_custom_tools_plan_disabled(self, business_id: str, tool_ids: list[str]) -> int: ...

    def restore_plan_disabled_custom_tools(self, business_id: str, tool_ids: list[str]) -> int: ...


class ToolCatalogPort(Protocol):
    """Read capability for the MCP-owned runtime tool catalog."""

    def list_system_tools(
        self,
        *,
        user_vertical: str,
        category: str | None = None,
        include_disabled: bool = False,
    ) -> list[dict[str, Any]]: ...

    def list_business_visible_tools(
        self,
        *,
        business_id: str,
        business_domain: str,
        category: str | None = None,
    ) -> list[dict[str, Any]]: ...

    def find_system_tool(self, tool_slug: str) -> dict[str, Any] | None: ...

    def find_business_visible_tool(
        self,
        *,
        tool_slug: str,
        business_id: str,
        business_domain: str,
    ) -> dict[str, Any] | None: ...

    def list_enabled_categories(self) -> list[str]: ...
