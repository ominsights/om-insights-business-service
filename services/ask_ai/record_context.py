"""Generic Ask AI record-context contract helpers.

Business Service owns record truth. These helpers normalize vertical-owned
record context into a compact CE-facing shape without teaching CE what a matter,
project, engagement, or future record means.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict

MAX_RECORD_CONTEXT_BLOCK_CHARS = 6000
RECORD_CONTEXT_VERSION = "ask_ai_record_context_v1"
RECORD_CONTEXT_SOURCE_TYPES = {
    "record_details",
    "record_summary",
    "record_events",
    "record_actions",
    "record_documents",
}


def build_record_context_payload(
    *,
    selector: dict[str, str],
    scope_context: Dict[str, Any],
) -> Dict[str, Any]:
    """Return the response-safe, prompt-safe record context payload for CE.

    The payload is intentionally vertical-neutral. Verticals may contribute rich
    source blocks, but the stable shape here is the selected-record working
    memory contract shared with Context Engine.
    """

    record = _record_details(scope_context)
    coverage = _coverage(scope_context)
    source_blocks = _source_blocks(scope_context)
    return {
        "record_context_version": RECORD_CONTEXT_VERSION,
        "domain": selector.get("domain") or None,
        "kind": selector["kind"],
        "id": selector["id"],
        "label": record.get("label"),
        "source_blocks": source_blocks,
        "coverage": {
            **coverage,
            **_block_counts(source_blocks),
            "source_types": [block["source_type"] for block in source_blocks],
            "source_block_count": len(source_blocks),
        },
    }


def record_context_hash(record_context: Dict[str, Any] | None, *, document_ids: list[str] | None = None) -> str | None:
    """Return a stable hash for prompt-visible selected-record working memory.

    The hash deliberately excludes request IDs, session IDs, timestamps, and
    other transport noise. If this changes often, CE will waste work and lawyers
    will get inconsistent follow-ups. Add new hash inputs only when they are
    prompt-visible or retrieval-affecting.
    """

    if not record_context_has_sources(record_context) and not document_ids:
        return None
    payload = {
        "version": RECORD_CONTEXT_VERSION,
        "record": {
            "domain": (record_context or {}).get("domain"),
            "kind": (record_context or {}).get("kind"),
            "id": (record_context or {}).get("id"),
        },
        "source_blocks": (record_context or {}).get("source_blocks") or [],
        "document_ids": sorted({str(item).strip() for item in (document_ids or []) if str(item).strip()}),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def record_context_has_sources(record_context: Dict[str, Any] | None) -> bool:
    """Return True when record context has prompt-visible source material."""

    return bool((record_context or {}).get("source_blocks"))


def record_scope_metadata_from_context(record_context: Dict[str, Any] | None) -> Dict[str, Any]:
    """Return compact metadata that can be exposed under structured_data.record_scope."""

    context = record_context or {}
    coverage = context.get("coverage") if isinstance(context.get("coverage"), dict) else {}
    source_types = [
        str(item)
        for item in coverage.get("source_types", [])
        if str(item or "").strip()
    ]
    return {
        "record_detail_count": int(coverage.get("record_detail_count") or 0),
        "event_count": int(coverage.get("event_count") or 0),
        "action_count": int(coverage.get("action_count") or 0),
        "source_block_count": int(coverage.get("source_block_count") or 0),
        "source_types": source_types,
        "has_record_context": bool(source_types),
    }


def _source_blocks(scope_context: Dict[str, Any]) -> list[dict[str, Any]]:
    raw_blocks = scope_context.get("source_blocks")
    if not isinstance(raw_blocks, list):
        return []

    blocks: list[dict[str, Any]] = []
    for raw in raw_blocks[:8]:
        if not isinstance(raw, dict):
            continue
        source_type = str(raw.get("source_type") or "").strip().lower()
        if source_type not in RECORD_CONTEXT_SOURCE_TYPES:
            continue
        content = _clip(raw.get("content"), MAX_RECORD_CONTEXT_BLOCK_CHARS)
        if not content:
            continue
        label = _clip(raw.get("label"), 120) or source_type.replace("_", " ").title()
        blocks.append(
            {
                "source_type": source_type,
                "label": label,
                "content": content,
                "count": _safe_int(raw.get("count"), default=1),
            }
        )
    return blocks


def _coverage(scope_context: Dict[str, Any]) -> dict[str, int]:
    raw = scope_context.get("source_coverage")
    coverage = raw if isinstance(raw, dict) else {}
    return {
        "linked_document_count": _safe_int(coverage.get("linked_document_count")),
        "skipped_unready_document_count": _safe_int(coverage.get("skipped_unready_document_count")),
    }


def _block_counts(source_blocks: list[dict[str, Any]]) -> dict[str, int]:
    detail_count = 0
    event_count = 0
    action_count = 0
    for block in source_blocks:
        count = max(1, _safe_int(block.get("count"), default=1))
        source_type = block.get("source_type")
        if source_type == "record_details":
            detail_count += count
        elif source_type == "record_events":
            event_count += count
        elif source_type == "record_actions":
            action_count += count
    return {
        "record_detail_count": detail_count,
        "event_count": event_count,
        "action_count": action_count,
    }


def _record_details(scope_context: Dict[str, Any]) -> Dict[str, Any]:
    for key in ("record", "matter", "project"):
        value = scope_context.get(key)
        if isinstance(value, dict):
            label = value.get("label") or value.get("title") or value.get("name")
            return {"label": str(label).strip() if label else None}
    return {"label": None}


def _safe_int(value: Any, *, default: int = 0) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _clip(value: Any, max_chars: int) -> str:
    text = _normalize_prompt_text(value)
    if not text:
        return ""
    if len(text) <= max_chars:
        return text
    return f"{text[: max_chars - 3].rstrip()}..."


def _normalize_prompt_text(value: Any) -> str:
    """Normalize text for prompts without flattening useful line structure."""

    lines = []
    for raw_line in str(value or "").splitlines():
        line = " ".join(raw_line.split())
        if line:
            lines.append(line)
    return "\n".join(lines)
