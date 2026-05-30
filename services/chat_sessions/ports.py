"""Ports owned by session services."""

from __future__ import annotations

from typing import Any, Protocol


class QueryTurnRecorderPort(Protocol):
    """Chat-session persistence capability used after successful query turns."""

    def ensure_query_session(self, **kwargs: Any) -> dict[str, Any]:
        """Load or create a canonical Ask AI query session."""

    def update_session_scope(self, **kwargs: Any) -> dict[str, Any]:
        """Persist the Business Service-owned active context for a session."""

    def record_query_turn(self, **kwargs: Any) -> dict[str, Any]:
        """Persist a query turn or return a best-effort skip reason."""
