"""Ports owned by session services."""

from __future__ import annotations

from typing import Any, Protocol


class QueryTurnRecorderPort(Protocol):
    """Chat-session persistence capability used after successful query turns."""

    def record_query_turn(self, **kwargs: Any) -> dict[str, Any]:
        """Persist a query turn or return a best-effort skip reason."""
