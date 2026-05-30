"""Ports owned by session services."""

from __future__ import annotations

from typing import Any, Protocol


class ChatSessionNotFoundError(Exception):
    """Raised when a browser references a chat session that no longer exists."""


class ChatSessionInFlightError(Exception):
    """Raised when a chat session already has a query in progress."""


class ChatSessionClientSessionRequiredError(Exception):
    """Raised when a first-turn query lacks the browser client session ID."""


class QueryTurnRecorderPort(Protocol):
    """Chat-session persistence capability used after successful query turns."""

    def ensure_query_session(self, **kwargs: Any) -> dict[str, Any]:
        """Load or create a canonical Ask AI query session."""

    def update_session_scope(self, **kwargs: Any) -> dict[str, Any]:
        """Persist the Business Service-owned active context for a session."""

    def acquire_query_lock(self, **kwargs: Any) -> dict[str, Any]:
        """Claim one active query slot for a canonical session."""

    def release_query_lock(self, **kwargs: Any) -> None:
        """Release a previously claimed query slot."""

    def record_query_turn(self, **kwargs: Any) -> dict[str, Any]:
        """Persist a query turn or return a best-effort skip reason."""
