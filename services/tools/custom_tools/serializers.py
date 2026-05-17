"""Custom-tool payload normalization and response mapping.

These helpers are pure shape translation. They keep lifecycle services focused
on workflow decisions rather than repeating dictionary plumbing.
"""

from __future__ import annotations

from typing import Any


def clean_payload(data: dict[str, Any], *, apply_defaults: bool = True) -> dict[str, Any]:
    """Return a stripped custom-tool authoring payload with defaults."""

    cleaned: dict[str, Any] = {}
    for key, value in (data or {}).items():
        if value is None:
            continue
        if isinstance(value, str):
            cleaned[key] = value.strip()
        elif isinstance(value, list):
            cleaned[key] = [str(item).strip() for item in value if str(item).strip()]
        else:
            cleaned[key] = value
    if apply_defaults:
        cleaned.setdefault("tags", [])
        cleaned.setdefault("usage_examples", [])
        cleaned.setdefault("output_format_hint", "auto")
        cleaned.setdefault("use_document_context", False)
        cleaned.setdefault("model", "gpt-4.1-mini")
        cleaned.setdefault("temperature", 0.3)
        cleaned.setdefault("max_tokens", 4000)
    return cleaned


def draft_to_response(doc: dict[str, Any] | None) -> dict[str, Any]:
    """Map a draft persistence document into the route-facing response shape."""

    if not doc:
        return {}
    return {
        "draft_id": doc.get("_id", ""),
        "business_id": doc.get("business_id", ""),
        "user_id": doc.get("user_id", ""),
        "payload": doc.get("payload", {}),
        "validation": doc.get("validation", {}),
        "status": doc.get("status", "draft"),
        "source_tool_id": doc.get("source_tool_id"),
        "published_tool_id": doc.get("published_tool_id"),
        "created_at": doc.get("created_at"),
        "updated_at": doc.get("updated_at"),
        "published_at": doc.get("published_at"),
    }


def doc_to_payload(doc: dict[str, Any]) -> dict[str, Any]:
    """Map a published tool document back to authoring payload fields."""

    impl = doc.get("implementation", {})
    return {
        "name": doc.get("name", ""),
        "description": doc.get("description", ""),
        "short_description": doc.get("short_description", ""),
        "category": doc.get("category", "analysis"),
        "tags": doc.get("tags", []),
        "icon": doc.get("icon", ""),
        "usage_examples": doc.get("usage_examples", []),
        "selection_hint": doc.get("selection_hint", ""),
        "user_instruction": doc.get("user_instruction", ""),
        "similar_tools_note": doc.get("similar_tools_note", ""),
        "output_format_hint": doc.get("output_format_hint", "auto"),
        "success_criteria": doc.get("success_criteria", ""),
        "use_document_context": doc.get(
            "use_document_context",
            "evidence_chunks" in (doc.get("requires") or []),
        ),
        "system_prompt": impl.get("system_prompt", ""),
        "model": impl.get("model", "gpt-4.1-mini"),
        "temperature": impl.get("temperature", 0.3),
        "max_tokens": impl.get("max_tokens", 4000),
    }


def doc_to_response(doc: dict[str, Any]) -> dict[str, Any]:
    """Map a published tool persistence document into the public API shape."""

    impl = doc.get("implementation", {})
    return {
        "tool_id": doc.get("_id", ""),
        "name": doc.get("name", ""),
        "slug": doc.get("slug", ""),
        "description": doc.get("description", ""),
        "short_description": doc.get("short_description", ""),
        "version": doc.get("version", "1.0.0"),
        "vertical": doc.get("vertical", "all"),
        "category": doc.get("category", ""),
        "tier": doc.get("tier", "free"),
        "tags": doc.get("tags", []),
        "usage_examples": doc.get("usage_examples", []),
        "selection_hint": doc.get("selection_hint", ""),
        "similar_tools_note": doc.get("similar_tools_note", ""),
        "user_instruction": doc.get("user_instruction", ""),
        "use_document_context": doc.get(
            "use_document_context",
            "evidence_chunks" in (doc.get("requires") or []),
        ),
        "output_format_hint": doc.get("output_format_hint", "auto"),
        "success_criteria": doc.get("success_criteria", ""),
        "contract_role": doc.get("contract_role", "consumer"),
        "selection_visibility": doc.get("selection_visibility", "explicit_only"),
        "icon": doc.get("icon", "tool"),
        "display_order": doc.get("display_order", 100),
        "is_featured": doc.get("is_featured", False),
        "available": True,
        "input_schema": doc.get("input_schema", {}),
        "input_contract": doc.get("input_contract", {}),
        "requires": doc.get("requires", []),
        "provides": doc.get("provides", []),
        "output_artifacts": doc.get("output_artifacts", {}),
        "timeout_class": doc.get("timeout_class", "standard"),
        "side_effect": doc.get("side_effect", "read"),
        "implementation_type": doc.get("implementation_type", impl.get("type", "template")),
        "implementation": {
            "type": impl.get("type", "template"),
            "prompt_template": impl.get("prompt_template", ""),
            "model": impl.get("model", "gpt-4.1-mini"),
            "max_tokens": impl.get("max_tokens", 4000),
            "temperature": impl.get("temperature", 0.3),
            "system_prompt": impl.get("system_prompt", ""),
        },
        "enabled": doc.get("enabled", False),
        "disabled_by_plan": doc.get("disabled_by_plan", False),
        "analytics": doc.get("analytics", {}),
        "created_at": doc.get("created_at"),
        "updated_at": doc.get("updated_at"),
        "created_by": doc.get("created_by", ""),
        "business_id": doc.get("business_id", ""),
        "source": "custom" if doc.get("created_by") != "system" else "system",
        "authoring": doc.get("authoring"),
    }
