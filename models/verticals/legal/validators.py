"""Legal vertical validation helpers shared by thin schema modules.

Keep these helpers pure and local to the Legal vertical. They exist so each
workflow module can stay small without duplicating list normalization rules.
"""

from __future__ import annotations

from typing import Any


def _empty_string_to_none(value: Any) -> Any:
    if isinstance(value, str) and not value.strip():
        return None
    return value


def _normalize_document_ids(value: Any) -> Any:
    if value is None:
        return []
    return value


def _trim_unique_document_ids(value: list[str] | None) -> list[str]:
    seen: set[str] = set()
    document_ids: list[str] = []
    for raw_id in value or []:
        document_id = raw_id.strip() if isinstance(raw_id, str) else ""
        if document_id and document_id not in seen:
            seen.add(document_id)
            document_ids.append(document_id)
    return document_ids


def _normalize_tags(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, str):
        return [tag.strip() for tag in value.split(",")]
    return value


def _trim_unique_tags(value: list[str] | None) -> list[str]:
    seen: set[str] = set()
    tags: list[str] = []
    for raw_tag in value or []:
        tag = raw_tag.strip() if isinstance(raw_tag, str) else ""
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            tags.append(tag)
    return tags


def _normalize_string_list(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return value


def _trim_unique_string_list(value: list[str] | None) -> list[str]:
    seen: set[str] = set()
    items: list[str] = []
    for raw_item in value or []:
        item = raw_item.strip() if isinstance(raw_item, str) else ""
        if item and item.lower() not in seen:
            seen.add(item.lower())
            items.append(item)
    return items


def _trim_optional_text(value: Any, *, max_length: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text[:max_length]
