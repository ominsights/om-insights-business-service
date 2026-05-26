"""Trusted generic record-scope resolution for Ask AI.

Ask AI treats matters, projects, engagements, audits, and future record types
as the same product primitive: a selected business record. Business Service
resolves that primitive here before Context Engine sees the request. CE receives
generic record context plus concrete document filters when linked documents are
retrieval-ready.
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
from services.ask_ai.record_context import (
    build_record_context_payload,
    record_context_has_sources,
    record_scope_metadata_from_context,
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


def _ensure_scoped_session_has_record_scope(request: "AskAiRequest") -> None:
    """Reject record-chat session ids that lost their trusted record selector."""
    session_id = str(getattr(request, "session_id", "") or "").strip()
    if not session_id.startswith(RECORD_CHAT_SESSION_PREFIX) or _record_scope_selector(request):
        return
    raise AskAiProxyServiceError(
        400,
        {
            "code": "RECORD_SCOPE_REQUIRED_FOR_SCOPED_SESSION",
            "message": "This scoped chat requires its selected record context. Reopen the record or choose Ask generally.",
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
    record_context = build_record_context_payload(
        selector=selector,
        scope_context=scope_context,
    )
    has_record_context = record_context_has_sources(record_context)
    record_scope = _record_scope_metadata(selector, scope_context, record_context)
    scope_mode = SCOPE_MODE_RECORD if document_ids else SCOPE_MODE_EMPTY_RECORD
    requested_session_id = str(getattr(request, "session_id", "") or ce_body.get("session_id") or "").strip()
    canonical_session_id = _record_chat_session_id(selector)

    filters = dict(ce_body.get("filters") or {})
    for key in ("document_id", "document_ids", "matter_id", "project_id"):
        filters.pop(key, None)
    filters["document_ids"] = document_ids
    ce_body["filters"] = filters
    ce_body.pop("document_filenames", None)
    ce_body["active_tools"] = _record_scope_active_tools(request.active_tools or ce_body.get("active_tools"))
    ce_body["session_id"] = canonical_session_id
    if has_record_context:
        ce_body["record_context"] = record_context
    else:
        ce_body.pop("record_context", None)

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
            "effective_session_id": canonical_session_id,
        }
    )
    session_id_corrected = bool(requested_session_id and requested_session_id != canonical_session_id)
    if session_id_corrected:
        metadata["session_id_corrected"] = True
    if explicit_document_ids:
        metadata["explicit_document_ids"] = explicit_document_ids
    ce_body["metadata"] = metadata

    if not document_ids and not has_record_context:
        return {
            "document_ids": document_ids,
            "record_scope": record_scope,
            "scope_mode": scope_mode,
            "effective_session_id": canonical_session_id,
            "requested_session_id": requested_session_id or None,
            "session_id_corrected": session_id_corrected,
            "empty_payload": _empty_record_payload(
                request_id=str(ce_body.get("request_id") or ""),
                record_scope=record_scope,
                effective_session_id=canonical_session_id,
            ),
        }

    if explicit_document_ids:
        metadata["additional_document_context"] = True

    return {
        "document_ids": document_ids,
        "record_scope": record_scope,
        "scope_mode": scope_mode,
        "effective_session_id": canonical_session_id,
        "requested_session_id": requested_session_id or None,
        "session_id_corrected": session_id_corrected,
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


def _append_record_scope_metadata(
    payload: Dict[str, Any],
    record_scope: Dict[str, Any],
    *,
    effective_session_id: str | None = None,
) -> None:
    """Attach generic record-scope response metadata without vertical nouns."""
    data = payload.get("data")
    if not isinstance(data, dict):
        return
    structured_data = data.get("structured_data")
    if not isinstance(structured_data, dict):
        structured_data = {}
    structured_data["record_scope"] = record_scope
    if effective_session_id:
        structured_data["effective_session_id"] = effective_session_id
    data["structured_data"] = structured_data
    context_strategy = data.get("context_strategy")
    if isinstance(context_strategy, dict) and effective_session_id:
        actual = context_strategy.get("actual")
        if not isinstance(actual, dict):
            actual = {}
        actual["effective_session_id"] = effective_session_id
        context_strategy["actual"] = actual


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
    source_blocks: list[dict[str, Any]] = []
    if description:
        source_blocks.append(
            {
                "source_type": "record_details",
                "label": "Project details",
                "content": f"Project: {project_name}\nDescription: {description[:900]}",
                "count": 1,
            }
        )
    if filenames:
        source_blocks.append(
            {
                "source_type": "record_documents",
                "label": "Linked project documents",
                "content": "Retrieval-ready linked documents:\n"
                + "\n".join(f"- {filename[:120]}" for filename in filenames),
                "count": len(document_ids),
            }
        )
    skipped_count = max(len(all_documents) - len(documents), 0)
    if skipped_count and not document_ids:
        source_blocks.append(
            {
                "source_type": "record_documents",
                "label": "Linked project documents",
                "content": (
                    f"{skipped_count} linked project document"
                    f"{'' if skipped_count == 1 else 's'} are still processing or unavailable for retrieval."
                ),
                "count": skipped_count,
            }
        )

    return {
        "record_id": project_id,
        "document_ids": document_ids,
        "source_blocks": source_blocks,
        "source_coverage": {
            "linked_document_count": len(document_ids),
            "skipped_unready_document_count": skipped_count,
        },
        "record": {
            "label": project_name,
            "description": description or None,
        },
    }


def _record_scope_metadata(
    selector: dict[str, str],
    scope_context: Dict[str, Any],
    record_context: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    coverage = scope_context.get("source_coverage") if isinstance(scope_context.get("source_coverage"), dict) else {}
    record = _record_details(scope_context)
    resolved_document_ids = _normalize_document_ids(scope_context.get("document_ids"))
    linked_count = (
        len(resolved_document_ids) if resolved_document_ids else int(coverage.get("linked_document_count") or 0)
    )
    skipped_count = int(coverage.get("skipped_unready_document_count") or 0)
    metadata = {
        "domain": selector.get("domain") or None,
        "kind": selector["kind"],
        "id": selector["id"],
        "label": record.get("label"),
        "linked_document_count": linked_count,
        "skipped_unready_document_count": skipped_count,
        "coverage_label": _coverage_label(linked_count, skipped_count),
    }
    metadata.update(record_scope_metadata_from_context(record_context))
    return metadata


def _empty_record_payload(
    *,
    request_id: str,
    record_scope: Dict[str, Any],
    effective_session_id: str | None = None,
) -> Dict[str, Any]:
    kind_label = str(record_scope.get("kind") or "record").replace("_", " ")
    return {
        "success": True,
        "data": {
            "request_id": request_id,
            "response": (
                f"No usable context is available for this {kind_label}. "
                "Add record details or linked documents, then ask again from this scoped chat."
            ),
            "response_mode": "auto",
            "tools_used": [],
            "sources": [],
            "execution_warnings": [
                {
                    "code": "RECORD_SCOPE_EMPTY",
                    "message": "No usable record details, events, actions, or linked documents were available.",
                }
            ],
            "structured_data": {
                "record_scope": record_scope,
                **({"effective_session_id": effective_session_id} if effective_session_id else {}),
            },
            "context_strategy": {
                "actual": {
                    "scope_mode": SCOPE_MODE_EMPTY_RECORD,
                    "answer_basis": "no_record_context",
                    "record_scope_domain": record_scope.get("domain"),
                    "record_scope_kind": record_scope.get("kind"),
                    "record_scope_id": record_scope.get("id"),
                    **({"effective_session_id": effective_session_id} if effective_session_id else {}),
                }
            },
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
    return _normalize_string_values(values)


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
