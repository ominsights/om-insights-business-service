"""Tool-control repositories.

Business Service owns tool requests and draft custom tools. Published custom
tools and the system catalog live in MCP Server's `mcp-server.tools`
collection; repositories with an `Mcp` prefix make that approved cross-database
boundary explicit.

This is the last intentional cross-database shortcut in the tool control plane.
Services consume it through `services.tools.ports`; a true microservice split
should replace these repositories with an MCP API/event-backed implementation
while keeping the service layer contract stable.
"""

from repositories.tools.custom_tool_draft_repository import CustomToolDraftRepository
from repositories.tools.mcp_custom_tool_repository import McpCustomToolRepository
from repositories.tools.mcp_tool_catalog_repository import McpToolCatalogRepository
from repositories.tools.tool_request_repository import ToolRequestRepository

# Backward-compatible class aliases inside the package import surface. New code
# should prefer the `Mcp*` names because they reveal the cross-database boundary.
CustomToolRepository = McpCustomToolRepository
ToolCatalogRepository = McpToolCatalogRepository

__all__ = [
    "CustomToolDraftRepository",
    "CustomToolRepository",
    "McpCustomToolRepository",
    "McpToolCatalogRepository",
    "ToolCatalogRepository",
    "ToolRequestRepository",
]
