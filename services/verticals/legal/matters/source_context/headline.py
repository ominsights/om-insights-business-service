"""Deterministic Legal brief source-delta headlines."""

from __future__ import annotations

from typing import Any


def brief_source_delta_headline(summary: dict[str, Any]) -> str:
    """Build one neutral sentence for the intelligence brief attention surface."""

    parts: list[str] = []
    if int(summary.get("court_signal_count") or 0):
        parts.append("Court record changed")
    if not parts and int(summary.get("initial_import_material_ready_count") or 0):
        return "Imported court order text is ready to add to this brief."
    if not parts and int(summary.get("initial_import_settling_count") or 0):
        return "Imported court material is still being incorporated."
    if int(summary.get("processing_enriched_count") or 0):
        parts.append(f"{_count_label(int(summary['processing_enriched_count']), 'document')} now searchable")
    if int(summary.get("content_changed_count") or 0):
        parts.append(f"{_count_label(int(summary['content_changed_count']), 'source')} changed")
    if int(summary.get("added_count") or 0):
        parts.append(f"{int(summary['added_count'])} new {_plural(int(summary['added_count']), 'source')}")
    if int(summary.get("removed_count") or 0):
        parts.append("checked material removed")
    if int(summary.get("context_changed_count") or 0):
        parts.append("document context changed")
    if not parts:
        return "Brief is current."
    return ". ".join(parts) + ". Refresh before relying."


def _count_label(count: int, singular: str) -> str:
    return f"{count} {_plural(count, singular)}"


def _plural(count: int, singular: str) -> str:
    return singular if count == 1 else f"{singular}s"
