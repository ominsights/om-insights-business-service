"""Custom Tool Service facade.

Business Service owns the custom-tool control plane:

Draft -> Validate -> Compile -> Publish -> Enable

Only validated, compiled tools are written into ``mcp-server.tools`` today. The
facade stays as the stable import surface while implementation details live in
`services.tools.custom_tools`.
"""

from __future__ import annotations

from typing import Optional

from config.settings import Settings
from repositories.tools import CustomToolDraftRepository
from services.billing_entitlements.ports import ResourceCounterPort
from services.common.outbox_service import OutboxService
from services.tools.authoring import (
    CustomToolCompiler,
    CustomToolPublisher,
    ToolQualityValidator,
)
from services.tools.custom_tools import (
    CustomToolDraftsMixin,
    CustomToolEventsMixin,
    CustomToolValidationError,
    PublishedCustomToolsMixin,
)
from services.tools.ports import CustomToolRegistryPort


class CustomToolService(
    CustomToolDraftsMixin,
    PublishedCustomToolsMixin,
    CustomToolEventsMixin,
):
    """Facade for custom tool drafts and published tool lifecycle."""

    def __init__(
        self,
        repo: CustomToolRegistryPort,
        draft_repo: CustomToolDraftRepository,
        settings: Settings,
        mcp_server_url: str = "http://localhost:8001",
        mcp_server_adapter=None,
        resource_counter_service: ResourceCounterPort | None = None,
        outbox_service: OutboxService | None = None,
    ):
        self._repo = repo
        self._draft_repo = draft_repo
        self._settings = settings
        self._mcp_server_url = mcp_server_url
        self._mcp_server_adapter = mcp_server_adapter
        self._resource_counter_service = resource_counter_service
        self._outbox_service = outbox_service
        self._validator = ToolQualityValidator()
        self._compiler = CustomToolCompiler()
        self._publisher = CustomToolPublisher(repo)

    def get_categories(self) -> list[str]:
        return ["search", "analysis", "generation", "lookup", "info"]

    def get_tool_limit(self, business_plan: Optional[str]) -> Optional[int]:
        """Resolve the plan-specific custom-tool limit for this service."""

        normalized = (business_plan or "").strip().lower()
        if normalized == "enterprise":
            return self._settings.custom_tool_limit_enterprise
        if normalized in {"professional", "pro"}:
            return self._settings.custom_tool_limit_pro
        return self._settings.custom_tool_limit_free


__all__ = ["CustomToolService", "CustomToolValidationError"]
