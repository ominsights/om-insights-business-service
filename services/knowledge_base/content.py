"""Knowledge Base content helpers.

KB entries are prompt-context snippets, not retrievable document blobs. This
module owns content hashing, token limits, previews, and persistence payload
construction so the service can tell the workflow story.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any

from shared_layer.utils import estimate_text_tokens

MAX_ENTRIES_PER_BUSINESS = 50
PREVIEW_LENGTH = 200
MAX_TOKENS_PER_ENTRY = 2500


def content_hash(content: str) -> str:
    """Return the stable SHA-256 identity for KB content."""

    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def content_preview(content: str) -> str:
    """Return the list-view preview for KB content."""

    preview = content[:PREVIEW_LENGTH].strip()
    if len(content) > PREVIEW_LENGTH:
        preview += "..."
    return preview


def validated_token_count(content: str) -> int:
    """Estimate and validate KB entry size for prompt stability."""

    token_count = estimate_text_tokens(content, use_tiktoken=True)
    if token_count > MAX_TOKENS_PER_ENTRY:
        raise ValueError(
            f"Knowledge Base entry too large ({token_count} tokens). "
            f"Limit is {MAX_TOKENS_PER_ENTRY} tokens per entry to ensure AI stability."
        )
    return token_count


def build_entry_doc(*, business_id: str, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Build the MongoDB document for a new inline KB entry."""

    content = data.get("content", "")
    token_count = validated_token_count(content)
    entry_id = f"kb_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc)

    return {
        "_id": entry_id,
        "entry_id": entry_id,
        "business_id": business_id,
        "entry_type": data.get("entry_type"),
        "title": data.get("title", "").strip(),
        "description": data.get("description", "").strip(),
        "scope": data.get("scope", "business"),
        "scope_ref": data.get("scope_ref"),
        "content_inline": content,
        "content_storage_key": None,
        "content_hash": content_hash(content),
        "content_preview": content_preview(content),
        "token_count": token_count,
        "content_format": data.get("content_format", "markdown"),
        "priority": data.get("priority", 50),
        "status": "active",
        "is_active": True,
        "auto_apply": data.get("auto_apply", False),
        "applicable_tools": data.get("applicable_tools", []),
        "tags": data.get("tags", []),
        "source_filename": data.get("source_filename"),
        "source_document_id": None,
        "mime_type": "text/markdown",
        "created_at": now,
        "updated_at": now,
        "created_by": user_id,
        "version": 1,
        "usage_count": 0,
        "last_used_at": None,
    }


def build_content_update(existing: dict[str, Any], new_content: str) -> dict[str, Any]:
    """Build fields for a KB content update and version bump."""

    return {
        "content_hash": content_hash(new_content),
        "token_count": validated_token_count(new_content),
        "content_preview": content_preview(new_content),
        "content_inline": new_content,
        "content_storage_key": None,
        "version": existing.get("version", 1) + 1,
    }
