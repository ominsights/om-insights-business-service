"""MCP Server outbound adapter.

This adapter is intentionally synchronous: its only current use is short,
best-effort cache invalidation from synchronous service flows. User-facing async
paths should use async adapters instead of blocking the event loop.

Future split note: when the MCP custom-tool registry stops using the approved
direct Mongo shortcut, add the critical-path publish/update/delete calls here
or in a sibling adapter with typed failures. Do not put HTTP calls in
`services.tools`.
"""

from __future__ import annotations

import time

import httpx
from shared_layer.logging import StructuredLogger

from config.settings import Settings

logger = StructuredLogger.get_logger("business-service")


class McpServerAdapter:
    """HTTP adapter for MCP Server control-plane calls."""

    def __init__(
        self,
        settings: Settings,
        *,
        timeout_seconds: float = 2.0,
        attempts: int = 2,
        retry_sleep_seconds: float = 1.0,
    ):
        self._base_url = settings.mcp_server_url.rstrip("/")
        self._internal_service_api_key = getattr(settings, "internal_service_api_key", "")
        self._timeout_seconds = timeout_seconds
        self._attempts = max(int(attempts or 1), 1)
        self._retry_sleep_seconds = max(float(retry_sleep_seconds or 0), 0)

    def invalidate_tool_cache(
        self,
        business_id: str,
        *,
        tool_id: str | None = None,
        action: str = "custom_tool_change",
        request_id: str | None = None,
    ) -> bool:
        """Best-effort tool cache invalidation. Never raises to callers."""
        headers = {}
        if request_id:
            headers["X-Correlation-Id"] = request_id
        if self._internal_service_api_key:
            headers["X-Internal-Service-Key"] = self._internal_service_api_key

        last_error_type: str | None = None
        for attempt in range(1, self._attempts + 1):
            try:
                response = httpx.post(
                    f"{self._base_url}/internal/cache/invalidate-tools",
                    params={"business_id": business_id},
                    headers=headers or None,
                    timeout=self._timeout_seconds,
                )
                response.raise_for_status()
                if attempt > 1:
                    logger.info(
                        "MCP cache invalidation succeeded after retry",
                        business_id=business_id,
                        tool_id=tool_id,
                        action=action,
                        attempt=attempt,
                    )
                return True
            except Exception as exc:
                last_error_type = type(exc).__name__
                if attempt < self._attempts:
                    time.sleep(self._retry_sleep_seconds)

        logger.warning(
            "MCP cache invalidation failed after retries",
            business_id=business_id,
            tool_id=tool_id,
            action=action,
            attempts=self._attempts,
            error_type=last_error_type,
        )
        return False
