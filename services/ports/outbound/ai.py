"""Outbound AI/capability ports used by business services."""

from __future__ import annotations

from typing import Any, Protocol


class StructuredExtractionPort(Protocol):
    """Context Engine structured extraction capability."""

    def extract_structured(
        self,
        payload: dict[str, Any],
        *,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Return a structured extraction result for a trusted payload."""


class ContextEngineQueryPort(Protocol):
    """Context Engine proxy-query capability."""

    async def execute_query_proxy(
        self,
        payload: dict[str, Any],
        *,
        timeout_seconds: float,
        request_id: str | None = None,
    ) -> Any:
        """Execute a browser-visible query and return a safe HTTP result."""
