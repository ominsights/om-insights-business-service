"""Shared Ask AI proxy DTOs and constants.

This module is intentionally lightweight so record-scope helpers and the
route-facing Ask AI facade can share typed service errors without importing
each other.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict

RECORD_CHAT_SESSION_PREFIX = "record_chat_"
EXPLICIT_DOCUMENT_SCOPE_ORIGINS = {
    "selected_document",
    "document_chat",
    "explicit_user_selection",
    "explicit_document",
}
SCOPE_MODE_GENERAL = "general"
SCOPE_MODE_DOCUMENT = "document"
SCOPE_MODE_RECORD = "record"
SCOPE_MODE_WORKSPACE_SEARCH = "workspace_search"
SCOPE_MODE_EMPTY_RECORD = "empty_record"


@dataclass(frozen=True)
class AskAiProxyResult:
    """Transport-neutral response data for the FastAPI route to serialize."""

    status_code: int
    content: Dict[str, Any]
    headers: Dict[str, str] | None = None


class AskAiProxyServiceError(Exception):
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
class AskAiIdentity:
    """Trusted caller context needed for CE proxying and entitlement checks."""

    business_id: str
    entitlement_user_id: str | None
    ce_user_id: str | None
    user_role: str
    user: dict[str, Any]

    @classmethod
    def from_user(cls, current_user: dict[str, Any], *, business_id: str) -> "AskAiIdentity":
        return cls(
            business_id=business_id,
            entitlement_user_id=current_user.get("sub") or current_user.get("user_id") or current_user.get("id"),
            ce_user_id=current_user.get("id") or current_user.get("sub") or current_user.get("user_id"),
            user_role=current_user.get("role") or "owner",
            user=current_user,
        )
