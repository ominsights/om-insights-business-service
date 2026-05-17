"""Knowledge Base response mapping."""

from __future__ import annotations

from typing import Any


def doc_to_response(doc: dict[str, Any], include_content: bool = False) -> dict[str, Any]:
    """Convert MongoDB document to API response dict."""

    response = {
        "entry_id": doc.get("entry_id", str(doc.get("_id", ""))),
        "business_id": doc.get("business_id", ""),
        "entry_type": doc.get("entry_type", ""),
        "title": doc.get("title", ""),
        "description": doc.get("description", ""),
        "scope": doc.get("scope", "business"),
        "scope_ref": doc.get("scope_ref"),
        "content_preview": doc.get("content_preview", ""),
        "token_count": doc.get("token_count", 0),
        "content_format": doc.get("content_format", "markdown"),
        "priority": doc.get("priority", 50),
        "status": doc.get("status", "active"),
        "is_active": doc.get("is_active", True),
        "disabled_by_plan": doc.get("disabled_by_plan", False),
        "auto_apply": doc.get("auto_apply", True),
        "applicable_tools": doc.get("applicable_tools", []),
        "tags": doc.get("tags", []),
        "source_filename": doc.get("source_filename"),
        "version": doc.get("version", 1),
        "usage_count": doc.get("usage_count", 0),
        "last_used_at": doc.get("last_used_at"),
        "created_at": doc.get("created_at"),
        "updated_at": doc.get("updated_at"),
        "created_by": doc.get("created_by"),
    }

    if include_content:
        response["content"] = doc.get("content_inline", "")

    return response
