"""Ports owned by the business profile bounded context."""

from __future__ import annotations

from typing import Any, Protocol


class BusinessLookupPort(Protocol):
    """Business profile lookup needed by cross-domain workflows."""

    def get_by_id(self, business_id: str) -> Any | None:
        """Return a business entity or None."""
