"""Tool control-plane wiring.

Business Service owns tool visibility, custom-tool authoring, and the MCP
catalog handoff. The current MCP database shortcut remains hidden behind local
ports/repositories so future MCP HTTP/event clients can replace it here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from container import Container
    from repositories.tools import (
        CustomToolDraftRepository,
        CustomToolRepository,
        ToolCatalogRepository,
        ToolRequestRepository,
    )
    from services.tools.custom_tool_service import CustomToolService
    from services.tools.tool_catalog_service import ToolCatalogService
    from services.tools.tool_config_service import ToolConfigService
    from services.tools.tool_request_service import ToolRequestService


class ToolsContainer:
    """Lazy tool-control-plane dependencies behind one local boundary."""

    def __init__(self, root: "Container"):
        self._root = root
        self._tool_request_repo = None
        self._tool_catalog_repo = None
        self._custom_tool_repo = None
        self._custom_tool_draft_repo = None
        self._tool_config_service = None
        self._tool_request_service = None
        self._custom_tool_service = None
        self._tool_catalog_service = None

    @property
    def tool_request_repo(self) -> "ToolRequestRepository":
        if self._tool_request_repo is None:
            from repositories.tools import ToolRequestRepository

            self._tool_request_repo = ToolRequestRepository(self._root.mongodb)
        return self._tool_request_repo

    @property
    def tool_catalog_repo(self) -> "ToolCatalogRepository":
        if self._tool_catalog_repo is None:
            from repositories.tools import ToolCatalogRepository

            self._tool_catalog_repo = ToolCatalogRepository(self._root.mongodb)
        return self._tool_catalog_repo

    @property
    def custom_tool_repo(self) -> "CustomToolRepository":
        if self._custom_tool_repo is None:
            from repositories.tools import CustomToolRepository

            self._custom_tool_repo = CustomToolRepository(self._root.mongodb)
        return self._custom_tool_repo

    @property
    def custom_tool_draft_repo(self) -> "CustomToolDraftRepository":
        if self._custom_tool_draft_repo is None:
            from repositories.tools import CustomToolDraftRepository

            self._custom_tool_draft_repo = CustomToolDraftRepository(self._root.mongodb)
        return self._custom_tool_draft_repo

    @property
    def tool_config_service(self) -> "ToolConfigService":
        if self._tool_config_service is None:
            from services.tools.tool_config_service import ToolConfigService

            self._tool_config_service = ToolConfigService(
                self._root.business_profile.business_repo,
                custom_tool_authoring_enabled=self._root.settings.is_custom_tool_authoring_enabled,
            )
        return self._tool_config_service

    @property
    def tool_request_service(self) -> "ToolRequestService":
        if self._tool_request_service is None:
            from services.tools.tool_request_service import ToolRequestService

            self._tool_request_service = ToolRequestService(
                tool_request_repo=self.tool_request_repo,
                business_repo=self._root.business_profile.business_repo,
            )
        return self._tool_request_service

    @property
    def custom_tool_service(self) -> "CustomToolService":
        if self._custom_tool_service is None:
            from services.tools.custom_tool_service import CustomToolService

            self._custom_tool_service = CustomToolService(
                repo=self.custom_tool_repo,
                draft_repo=self.custom_tool_draft_repo,
                settings=self._root.settings,
                mcp_server_url=self._root.settings.mcp_server_url,
                mcp_server_adapter=self._root.mcp_server_adapter,
                resource_counter_service=self._root.billing_entitlements.resource_counter_service,
                outbox_service=self._root.common.outbox_service,
            )
        return self._custom_tool_service

    @property
    def tool_catalog_service(self) -> "ToolCatalogService":
        if self._tool_catalog_service is None:
            from services.tools.tool_catalog_service import ToolCatalogService

            self._tool_catalog_service = ToolCatalogService(self.tool_catalog_repo)
        return self._tool_catalog_service
