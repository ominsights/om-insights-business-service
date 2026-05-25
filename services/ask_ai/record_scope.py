"""Trusted generic record-scope resolution for Ask AI.

Ask AI treats matters, projects, engagements, audits, and future record types
as the same product primitive: a record with linked retrieval-ready documents.
Business Service resolves that primitive here before Context Engine sees the
request. CE receives only generic scope metadata and document filters.
"""

from __future__ import annotations

from typing import Any, Dict

from models.ask_ai.schemas import AskAiRequest
from services.ask_ai.document_scope import (
    _normalize_document_ids,
    _normalize_string_values,
    _retrieval_ready_documents,
    _trusted_explicit_document_ids,
)
from services.ask_ai.types import (
    RECORD_CHAT_SESSION_PREFIX,
    SCOPE_MODE_DOCUMENT,
    SCOPE_MODE_EMPTY_RECORD,
    SCOPE_MODE_GENERAL,
    SCOPE_MODE_RECORD,
    SCOPE_MODE_WORKSPACE_SEARCH,
    AskAiProxyServiceError,
)
from services.verticals.contracts import RecordScopeResolutionError
from services.verticals.dispatch.record_scope import build_record_scope_context

WORKSPACE_PROJECT_KIND = "project"
WORKSPACE_PROJECT_DOMAIN = "workspace"
DOCUMENT_SEARCH_TOOL = "document_search"


def _ensure_supported_record_scope(request: "AskAiRequest") -> None:
    """Validate only selector shape before trusted resolution runs."""
    selector = _record_scope_selector(request)
    if selector and (not selector["kind"] or not selector["id"]):
        raise AskAiProxyServiceError(
            400,
            {
                "code": "INVALID_RECORD_SCOPE",
                "message": "Record scope requires a kind and id.",
            },
        )


def _apply_record_scope(
    *,
    business_id: str,
    request: "AskAiRequest",
    ce_body: Dict[str, Any],
    container: Any | None = None,
    scope_context_builder: Any | None = None,
) -> Dict[str, Any] | None:
    """Resolve one selected record into CE-safe filters and metadata."""
    selector = _record_scope_selector(request)
    if not selector:
        return None

    scope_context = _resolve_record_scope_context(
        business_id=business_id,
        selector=selector,
        container=container,
        scope_context_builder=scope_context_builder,
    )
    explicit_document_ids = _trusted_explicit_document_ids(container, business_id, ce_body)
    document_ids = _normalize_document_ids(
        [
            *(_normalize_document_ids(scope_context.get("document_ids"))),
            *explicit_document_ids,
        ]
    )
    record_scope = _record_scope_metadata(selector, scope_context)
    scope_mode = SCOPE_MODE_RECORD if document_ids else SCOPE_MODE_EMPTY_RECORD

    filters = dict(ce_body.get("filters") or {})
    for key in ("document_id", "document_ids", "matter_id", "project_id"):
        filters.pop(key, None)
    filters["document_ids"] = document_ids
    ce_body["filters"] = filters
    ce_body.pop("document_filenames", None)
    ce_body["active_tools"] = _record_scope_active_tools(request.active_tools or ce_body.get("active_tools"))
    ce_body["session_id"] = _record_chat_session_id(selector)

    _strip_client_scope_metadata(ce_body)
    metadata = ce_body["metadata"]
    metadata.update(
        {
            "scope_mode": scope_mode,
            "record_scope": {
                "domain": selector.get("domain") or None,
                "kind": selector["kind"],
                "id": selector["id"],
            },
            "record_scope_context": record_scope,
            "retrieval_query": request.query.strip(),
        }
    )
    if explicit_document_ids:
        metadata["explicit_document_ids"] = explicit_document_ids
    ce_body["metadata"] = metadata

    if not document_ids:
        return {
            "document_ids": document_ids,
            "record_scope": record_scope,
            "scope_mode": scope_mode,
            "empty_payload": _empty_record_payload(
                request_id=str(ce_body.get("request_id") or ""),
                record_scope=record_scope,
            ),
        }

    prompt_context = str(scope_context.get("prompt_context") or "").strip()
    if prompt_context:
        if explicit_document_ids:
            prompt_context = (
                f"{prompt_context}\n"
                "Additional explicitly selected documents are also allowed for this question."
            )
        # CE currently consumes BS-owned record orientation through the query text.
        # The response-safe `record_scope_context` metadata is for trace/UI only.
        ce_body["query"] = f"{prompt_context}\n\nUser question:\n{request.query.strip()}"

    return {
        "document_ids": document_ids,
        "record_scope": record_scope,
        "scope_mode": scope_mode,
    }


def _derive_scope_mode(ce_body: Dict[str, Any]) -> str:
    """Set the CE-facing scope mode for non-record Ask AI requests."""
    filters = ce_body.get("filters") if isinstance(ce_body.get("filters"), dict) else {}
    metadata = dict(ce_body.get("metadata") or {})

    if filters.get("document_ids") == []:
        scope_mode = SCOPE_MODE_EMPTY_RECORD
    elif filters.get("document_id") or filters.get("document_ids"):
        scope_mode = SCOPE_MODE_DOCUMENT
    elif metadata.get("workspace_search_intent") is True or _has_explicit_document_search_tool(ce_body):
        scope_mode = SCOPE_MODE_WORKSPACE_SEARCH
        metadata["workspace_search_intent"] = True
    else:
        scope_mode = SCOPE_MODE_GENERAL

    metadata["scope_mode"] = scope_mode
    ce_body["metadata"] = metadata
    return scope_mode


def _append_record_scope_metadata(payload: Dict[str, Any], record_scope: Dict[str, Any]) -> None:
    """Attach generic record-scope response metadata without vertical nouns."""
    data = payload.get("data")
    if not isinstance(data, dict):
        return
    structured_data = data.get("structured_data")
    if not isinstance(structured_data, dict):
        structured_data = {}
    structured_data["record_scope"] = record_scope
    data["structured_data"] = structured_data


def _record_scope_selector(request: "AskAiRequest") -> dict[str, str] | None:
    """Read the single supported Ask AI record-scope selector."""
    return _generic_record_scope_selector(request)


def _resolve_record_scope_context(
    *,
    business_id: str,
    selector: dict[str, str],
    container: Any | None,
    scope_context_builder: Any | None,
) -> dict[str, Any]:
    if selector["kind"] == WORKSPACE_PROJECT_KIND:
        return _build_project_record_ask_context(container, business_id, selector["id"])

    builder = scope_context_builder or build_record_scope_context
    try:
        return builder(scope_type=selector["kind"], business_id=business_id, record_id=selector["id"])
    except RecordScopeResolutionError as exc:
        raise AskAiProxyServiceError(
            exc.status_code,
            {"code": exc.code, "message": exc.message, "status": exc.status},
        ) from exc


def _build_project_record_ask_context(container: Any | None, business_id: str, project_id: str) -> Dict[str, Any]:
    """Resolve a workspace project into the same context shape verticals return."""
    if container is None:
        raise AskAiProxyServiceError(
            500,
            {"code": "QUERY_PROXY_MISCONFIGURED", "message": "Ask AI proxy is not configured"},
        )
    project = container.project_repo.find_by_id(project_id, business_id)
    if not project:
        raise AskAiProxyServiceError(
            404,
            {
                "code": "PROJECT_NOT_FOUND",
                "message": "This project is not available for this workspace.",
            },
        )

    all_documents = container.document_repo.find_by_project(project_id, business_id)
    documents = _retrieval_ready_documents(all_documents)
    document_ids = _normalize_document_ids(document.get("document_id") or document.get("_id") for document in documents)
    filenames = [
        str(document.get("filename")).strip()
        for document in documents[:8]
        if str(document.get("filename") or "").strip()
    ]
    project_name = project.get("name") or "Untitled project"
    description = str(project.get("description") or "").strip()
    prompt_lines = [
        "Record context for this question. Use only linked record document search results.",
        f"Record: {project_name}",
    ]
    if description:
        prompt_lines.append(f"Description: {description[:300]}")
    if filenames:
        prompt_lines.append("Linked documents:")
        prompt_lines.extend(f"- {filename[:120]}" for filename in filenames)
    prompt_lines.extend(
        [
            "If the answer is not found in these linked record documents, say: Not found in the linked record sources.",
            "Do not use other business documents unless the user explicitly selected workspace search.",
        ]
    )

    return {
        "record_id": project_id,
        "document_ids": document_ids,
        "prompt_context": "\n".join(prompt_lines),
        "source_coverage": {
            "linked_document_count": len(document_ids),
            "skipped_unready_document_count": max(len(all_documents) - len(documents), 0),
        },
        "record": {
            "label": project_name,
            "description": description or None,
        },
    }


def _record_scope_metadata(selector: dict[str, str], scope_context: Dict[str, Any]) -> Dict[str, Any]:
    coverage = scope_context.get("source_coverage") if isinstance(scope_context.get("source_coverage"), dict) else {}
    record = _record_details(scope_context)
    resolved_document_ids = _normalize_document_ids(scope_context.get("document_ids"))
    linked_count = (
        len(resolved_document_ids) if resolved_document_ids else int(coverage.get("linked_document_count") or 0)
    )
    skipped_count = int(coverage.get("skipped_unready_document_count") or 0)
    return {
        "domain": selector.get("domain") or None,
        "kind": selector["kind"],
        "id": selector["id"],
        "label": record.get("label"),
        "linked_document_count": linked_count,
        "skipped_unready_document_count": skipped_count,
        "coverage_label": _coverage_label(linked_count, skipped_count),
    }


def _empty_record_payload(*, request_id: str, record_scope: Dict[str, Any]) -> Dict[str, Any]:
    kind_label = str(record_scope.get("kind") or "record").replace("_", " ")
    return {
        "success": True,
        "data": {
            "request_id": request_id,
            "response": (
                f"No linked documents are available for this {kind_label}. "
                "Add documents to the record, then ask again from this scoped chat."
            ),
            "response_mode": "auto",
            "tools_used": [],
            "sources": [],
            "execution_warnings": [
                {
                    "code": "RECORD_SCOPE_EMPTY",
                    "message": "No linked record documents were available for this scoped question.",
                }
            ],
            "structured_data": {"record_scope": record_scope},
        },
    }


def _strip_client_scope_metadata(ce_body: Dict[str, Any]) -> None:
    metadata = dict(ce_body.get("metadata") or {})
    # Browser-supplied KB ids are not a record-scope composer contract.
    # KB application remains a BS/CE policy path, not user-authored scope metadata.
    for key in (
        "kb_entry_ids",
        "knowledge_base_entry_ids",
        "document_id",
        "document_ids",
        "retrieval_query",
        "record_scope",
        "record_scope_context",
        "matter_id",
        "matter_scope",
        "project_id",
        "project_scope",
        "scope_mode",
    ):
        metadata.pop(key, None)
    ce_body["metadata"] = metadata


def _record_scope_active_tools(values: Any) -> list[str]:
    selected_tools = _normalize_string_values(values)
    return [
        DOCUMENT_SEARCH_TOOL,
        *[tool for tool in selected_tools if tool != DOCUMENT_SEARCH_TOOL],
    ]


def _generic_record_scope_selector(request: "AskAiRequest") -> dict[str, str] | None:
    scope = getattr(request, "record_scope", None)
    if not scope:
        return None
    kind = str(getattr(scope, "kind", "") or "").strip().lower()
    record_id = str(getattr(scope, "id", "") or "").strip()
    if not kind or not record_id:
        return {"kind": kind, "id": record_id, "domain": ""}
    domain = str(getattr(scope, "domain", "") or "").strip().lower()
    return {"kind": kind, "id": record_id, "domain": domain}


def _record_chat_session_id(selector: dict[str, str]) -> str:
    domain = _safe_session_part(selector.get("domain") or "generic")
    kind = _safe_session_part(selector["kind"])
    record_id = _safe_session_part(selector["id"])
    return f"{RECORD_CHAT_SESSION_PREFIX}{domain}_{kind}_{record_id}"


def _record_details(scope_context: Dict[str, Any]) -> Dict[str, Any]:
    for key in ("record", "matter", "project"):
        value = scope_context.get(key)
        if isinstance(value, dict):
            label = value.get("label") or value.get("title") or value.get("name")
            return {"label": str(label).strip() if label else None}
    return {"label": None}


def _coverage_label(linked_count: int, skipped_count: int) -> str:
    linked_text = "1 linked document" if linked_count == 1 else f"{linked_count} linked documents"
    if skipped_count <= 0:
        return linked_text
    skipped_text = "1 unready document skipped" if skipped_count == 1 else f"{skipped_count} unready documents skipped"
    return f"{linked_text}; {skipped_text}"


def _has_explicit_document_search_tool(ce_body: Dict[str, Any]) -> bool:
    return DOCUMENT_SEARCH_TOOL in {tool.lower() for tool in _normalize_string_values(ce_body.get("active_tools"))}


def _safe_session_part(value: str) -> str:
    return "".join(char if char.isalnum() or char in {"-", "_"} else "_" for char in str(value or "").strip())[:120]
