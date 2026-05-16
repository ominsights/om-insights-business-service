"""Inbound vertical ports consumed by core services.

Core workflows should depend on these contracts rather than Legal/Medical/CA
service classes. Today Legal is the only implementation; when the second
vertical arrives, register another implementation without changing core
business logic.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


class VerticalAttentionCollectorPort(Protocol):
    """A vertical-owned source of dashboard attention records."""

    domain: str

    def collect_attention(self, business_id: str, *, limit: int) -> list[dict[str, Any]]:
        """Return normalized dashboard attention items for one business."""


@dataclass(slots=True)
class RecordScopeResolutionError(Exception):
    """Typed resolver failure safe for generic query routes to translate."""

    code: str
    message: str
    status_code: int = 503
    status: str = "resolver_error"


class RecordScopeResolverPort(Protocol):
    """A vertical-owned resolver for a generic Ask AI record scope."""

    scope_type: str

    def build_context(self, *, business_id: str, record_id: str) -> dict[str, Any]:
        """Return trusted context for one scoped record."""
