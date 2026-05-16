"""Shared query proxy DTOs and constants.

This module is intentionally lightweight so record-scope helpers and the route-facing
query facade can share typed service errors without importing each other.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict

MATTER_CHAT_SESSION_PREFIX = "matter_chat_"
PROJECT_CHAT_SESSION_PREFIX = "project_chat_"
EXPLICIT_DOCUMENT_SCOPE_ORIGINS = {
    "selected_document",
    "document_chat",
    "explicit_user_selection",
    "explicit_document",
}
SUPPORTED_RECORD_SCOPE_KINDS = {"matter", "project"}


@dataclass(frozen=True)
class QueryProxyResult:
    """Transport-neutral response data for the FastAPI route to serialize."""

    status_code: int
    content: Dict[str, Any]
    headers: Dict[str, str] | None = None


class QueryProxyServiceError(Exception):
    """Typed service error that routes convert into HTTP exceptions."""

    def __init__(
        self,
        status_code: int,
        detail: Dict[str, Any],
        headers: Dict[str, str] | None = None,
    ):
        self.status_code = status_code
        self.detail = detail
        self.headers = headers
        super().__init__(str(detail.get("code") or status_code))


@dataclass(frozen=True)
class QueryProxyIdentity:
    """Trusted caller context needed for CE proxying and entitlement checks."""

    business_id: str
    entitlement_user_id: str | None
    ce_user_id: str | None
    user_role: str
    user: dict[str, Any]

    @classmethod
    def from_user(
        cls, current_user: dict[str, Any], *, business_id: str
    ) -> "QueryProxyIdentity":
        return cls(
            business_id=business_id,
            entitlement_user_id=current_user.get("sub")
            or current_user.get("user_id")
            or current_user.get("id"),
            ce_user_id=current_user.get("id") or current_user.get("sub"),
            user_role=current_user.get("role") or "owner",
            user=current_user,
        )
