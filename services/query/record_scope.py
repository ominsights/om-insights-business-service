"""Trusted record scope resolution for the query proxy.

Display labels are never retrieval authority; the Business Service resolves
record scopes against authenticated tenant data here.
"""

from __future__ import annotations

from typing import Any, Dict

from models.query.schemas import QueryProxyRequest
from services.ports.inbound.verticals import RecordScopeResolutionError
from services.query.document_scope import (
    _normalize_document_ids,
    _normalize_string_values,
    _retrieval_ready_documents,
    _trusted_explicit_document_ids,
)
from services.query.types import (
    MATTER_CHAT_SESSION_PREFIX,
    PROJECT_CHAT_SESSION_PREFIX,
    SUPPORTED_RECORD_SCOPE_KINDS,
    QueryProxyServiceError,
)
from services.verticals.dispatch.record_scope import (
    build_record_scope_context,
)


def _matter_chat_session_id(matter_id: str) -> str:
    return f"{MATTER_CHAT_SESSION_PREFIX}{matter_id}"


def _project_chat_session_id(project_id: str) -> str:
    return f"{PROJECT_CHAT_SESSION_PREFIX}{project_id}"


def _record_scope_selector(request: "QueryProxyRequest") -> dict[str, str] | None:
    scope = getattr(request, "record_scope", None)
    if not scope:
        return None
    kind = str(getattr(scope, "kind", "") or "").strip().lower()
    record_id = str(getattr(scope, "id", "") or "").strip()
    if not kind or not record_id:
        return None
    domain = str(getattr(scope, "domain", "") or "").strip().lower()
    return {"kind": kind, "id": record_id, "domain": domain}


def _ensure_supported_record_scope(request: "QueryProxyRequest") -> None:
    selector = _record_scope_selector(request)
    if selector and selector["kind"] not in SUPPORTED_RECORD_SCOPE_KINDS:
        raise QueryProxyServiceError(
            400,
            {
                "code": "UNSUPPORTED_RECORD_SCOPE",
                "message": "This record scope is not supported for Ask AI.",
            },
        )


def _record_scope_id_for_kind(
    request: "QueryProxyRequest", *, kind: str, legacy_id: Any
) -> str:
    selector = _record_scope_selector(request)
    legacy = str(legacy_id or "").strip()
    if not selector:
        return legacy
    if selector["kind"] != kind:
        if legacy:
            raise QueryProxyServiceError(
                400,
                {
                    "code": "CONFLICTING_RECORD_SCOPE",
                    "message": "Use one record scope selector for a query.",
                },
            )
        return ""
    if legacy and legacy != selector["id"]:
        raise QueryProxyServiceError(
            400,
            {
                "code": "CONFLICTING_RECORD_SCOPE",
                "message": "Legacy and generic record scope selectors do not match.",
            },
        )
    return selector["id"]


def _record_scope_active_tools(values: Any) -> list[str]:
    selected_tools = _normalize_string_values(values)
    return [
        "document_search",
        *[tool for tool in selected_tools if tool != "document_search"],
    ]


def _matter_scope_metadata(scope_context: Dict[str, Any]) -> Dict[str, Any]:
    coverage = (
        scope_context.get("source_coverage")
        if isinstance(scope_context.get("source_coverage"), dict)
        else {}
    )
    return {
        "matter_id": scope_context.get("matter_id"),
        "linked_document_count": int(coverage.get("linked_document_count") or 0),
        "skipped_unready_document_count": int(
            coverage.get("skipped_unready_document_count") or 0
        ),
        "timeline_event_count": int(coverage.get("timeline_event_count") or 0),
        "verified_obligation_count": int(
            coverage.get("verified_obligation_count") or 0
        ),
    }


def _append_matter_scope_metadata(
    payload: Dict[str, Any], matter_scope: Dict[str, Any]
) -> None:
    data = payload.get("data")
    if not isinstance(data, dict):
        return
    structured_data = data.get("structured_data")
    if not isinstance(structured_data, dict):
        structured_data = {}
    structured_data["matter_scope"] = matter_scope
    data["structured_data"] = structured_data


def _append_project_scope_metadata(
    payload: Dict[str, Any], project_scope: Dict[str, Any]
) -> None:
    data = payload.get("data")
    if not isinstance(data, dict):
        return
    structured_data = data.get("structured_data")
    if not isinstance(structured_data, dict):
        structured_data = {}
    structured_data["project_scope"] = project_scope
    data["structured_data"] = structured_data


def _matter_no_linked_documents_payload(
    *, request_id: str, matter_scope: Dict[str, Any]
) -> Dict[str, Any]:
    return {
        "success": True,
        "data": {
            "request_id": request_id,
            "response": (
                "Link documents to this matter before asking questions about it. "
                "Add the latest order PDF or case file, then ask again from this matter page."
            ),
            "response_mode": "auto",
            "tools_used": [],
            "sources": [],
            "execution_warnings": [
                {
                    "code": "MATTER_NO_LINKED_DOCUMENTS",
                    "message": "No linked matter documents were available for this matter-scoped question.",
                }
            ],
            "structured_data": {"matter_scope": matter_scope},
        },
    }


def _project_no_linked_documents_payload(
    *, request_id: str, project_scope: Dict[str, Any]
) -> Dict[str, Any]:
    return {
        "success": True,
        "data": {
            "request_id": request_id,
            "response": (
                "Add documents to this project before asking questions about it. "
                "Upload or move files into the project, then ask again from this scoped chat."
            ),
            "response_mode": "auto",
            "tools_used": [],
            "sources": [],
            "execution_warnings": [
                {
                    "code": "PROJECT_NO_LINKED_DOCUMENTS",
                    "message": "No project documents were available for this project-scoped question.",
                }
            ],
            "structured_data": {"project_scope": project_scope},
        },
    }


def _strip_client_scope_metadata(ce_body: Dict[str, Any]) -> None:
    metadata = dict(ce_body.get("metadata") or {})
    for key in (
        "kb_entry_ids",
        "knowledge_base_entry_ids",
        "document_id",
        "document_ids",
        "retrieval_query",
        "record_scope",
        "matter_id",
        "matter_scope",
        "project_id",
        "project_scope",
    ):
        metadata.pop(key, None)
    ce_body["metadata"] = metadata


def _build_project_record_ask_context(
    container: Any, business_id: str, project_id: str
) -> Dict[str, Any]:
    project = container.project_repo.find_by_id(project_id, business_id)
    if not project:
        raise QueryProxyServiceError(
            404,
            {
                "code": "PROJECT_NOT_FOUND",
                "message": "This project is not available for this workspace.",
            },
        )

    all_documents = container.document_repo.find_by_project(project_id, business_id)
    documents = _retrieval_ready_documents(all_documents)
    document_ids = _normalize_document_ids(
        document.get("document_id") or document.get("_id") for document in documents
    )
    filenames = [
        str(document.get("filename")).strip()
        for document in documents[:8]
        if str(document.get("filename") or "").strip()
    ]
    project_name = project.get("name") or "Untitled project"
    description = str(project.get("description") or "").strip()
    prompt_lines = [
        "Project record context for this question. Use only linked project document search results.",
        f"Project: {project_name}",
    ]
    if description:
        prompt_lines.append(f"Description: {description[:300]}")
    if filenames:
        prompt_lines.append("Project documents:")
        prompt_lines.extend(f"- {filename[:120]}" for filename in filenames)
    prompt_lines.extend(
        [
            "If the answer is not found in these project documents, say: Not found in the linked project sources.",
            "Do not use other business documents unless they are linked to this project scope.",
        ]
    )

    return {
        "project_id": project_id,
        "document_ids": document_ids,
        "prompt_context": "\n".join(prompt_lines),
        "source_coverage": {
            "linked_document_count": len(document_ids),
            "skipped_unready_document_count": max(
                len(all_documents) - len(documents), 0
            ),
        },
        "project": {
            "title": project_name,
            "description": description or None,
        },
    }


def _project_scope_metadata(scope_context: Dict[str, Any]) -> Dict[str, Any]:
    coverage = (
        scope_context.get("source_coverage")
        if isinstance(scope_context.get("source_coverage"), dict)
        else {}
    )
    project = (
        scope_context.get("project")
        if isinstance(scope_context.get("project"), dict)
        else {}
    )
    return {
        "project_id": scope_context.get("project_id"),
        "title": project.get("title"),
        "linked_document_count": int(coverage.get("linked_document_count") or 0),
        "skipped_unready_document_count": int(
            coverage.get("skipped_unready_document_count") or 0
        ),
    }


def _apply_matter_record_scope(
    *,
    business_id: str,
    request: "QueryProxyRequest",
    ce_body: Dict[str, Any],
    container: Any | None = None,
    scope_context_builder: Any | None = None,
) -> Dict[str, Any] | None:
    """Constrain a query to one matter record when a matter selector is present."""
    matter_id = _record_scope_id_for_kind(
        request, kind="matter", legacy_id=request.matter_id
    )
    if not matter_id:
        return None

    builder = scope_context_builder or build_record_scope_context
    try:
        scope_context = builder(
            scope_type="matter", business_id=business_id, record_id=matter_id
        )
    except RecordScopeResolutionError as exc:
        raise QueryProxyServiceError(
            exc.status_code,
            {"code": exc.code, "message": exc.message, "status": exc.status},
        ) from exc
    explicit_document_ids = _trusted_explicit_document_ids(
        container, business_id, ce_body
    )
    document_ids = _normalize_document_ids(
        [
            *(_normalize_document_ids(scope_context.get("document_ids"))),
            *explicit_document_ids,
        ]
    )
    matter_scope = _matter_scope_metadata(scope_context)

    filters = dict(ce_body.get("filters") or {})
    filters.pop("document_id", None)
    filters.pop("document_ids", None)
    filters.pop("matter_id", None)
    filters.pop("project_id", None)
    filters["document_ids"] = document_ids
    ce_body["filters"] = filters
    ce_body.pop("document_filenames", None)
    ce_body["active_tools"] = _record_scope_active_tools(
        request.active_tools or ce_body.get("active_tools")
    )
    ce_body["session_id"] = _matter_chat_session_id(matter_id)

    _strip_client_scope_metadata(ce_body)
    metadata = ce_body["metadata"]
    metadata.update(
        {
            "matter_record_ask": True,
            "matter_id": matter_id,
            "matter_scope": matter_scope,
            "retrieval_query": request.query.strip(),
        }
    )
    if explicit_document_ids:
        metadata["explicit_document_ids"] = explicit_document_ids
    ce_body["metadata"] = metadata

    if not document_ids:
        return {
            "document_ids": document_ids,
            "matter_scope": matter_scope,
            "empty_payload": _matter_no_linked_documents_payload(
                request_id=str(ce_body.get("request_id") or ""),
                matter_scope=matter_scope,
            ),
        }

    prompt_context = str(scope_context.get("prompt_context") or "").strip()
    if prompt_context:
        if explicit_document_ids:
            prompt_context = (
                f"{prompt_context}\n"
                "Additional explicitly selected documents are also allowed for this question."
            )
        ce_body["query"] = (
            f"{prompt_context}\n\nLawyer question:\n{request.query.strip()}"
        )

    return {
        "document_ids": document_ids,
        "matter_scope": matter_scope,
    }


def _apply_project_record_scope(
    *,
    business_id: str,
    request: "QueryProxyRequest",
    ce_body: Dict[str, Any],
    container: Any | None = None,
) -> Dict[str, Any] | None:
    """Constrain a query to one workspace project's linked document record."""
    matter_id = _record_scope_id_for_kind(
        request, kind="matter", legacy_id=request.matter_id
    )
    project_id = _record_scope_id_for_kind(
        request, kind="project", legacy_id=request.project_id
    )
    if not project_id or matter_id:
        return None

    if container is None:
        raise QueryProxyServiceError(
            500,
            {"code": "QUERY_PROXY_MISCONFIGURED", "message": "Query proxy is not configured"},
        )
    scope_context = _build_project_record_ask_context(container, business_id, project_id)
    explicit_document_ids = _trusted_explicit_document_ids(
        container, business_id, ce_body
    )
    document_ids = _normalize_document_ids(
        [
            *(_normalize_document_ids(scope_context.get("document_ids"))),
            *explicit_document_ids,
        ]
    )
    project_scope = _project_scope_metadata(scope_context)

    filters = dict(ce_body.get("filters") or {})
    filters.pop("document_id", None)
    filters.pop("document_ids", None)
    filters.pop("matter_id", None)
    filters.pop("project_id", None)
    filters["document_ids"] = document_ids
    ce_body["filters"] = filters
    ce_body.pop("document_filenames", None)
    ce_body["active_tools"] = _record_scope_active_tools(
        request.active_tools or ce_body.get("active_tools")
    )
    ce_body["session_id"] = _project_chat_session_id(project_id)

    _strip_client_scope_metadata(ce_body)
    metadata = ce_body["metadata"]
    metadata.update(
        {
            "project_record_ask": True,
            "project_id": project_id,
            "project_scope": project_scope,
            "retrieval_query": request.query.strip(),
        }
    )
    if explicit_document_ids:
        metadata["explicit_document_ids"] = explicit_document_ids
    ce_body["metadata"] = metadata

    if not document_ids:
        return {
            "document_ids": document_ids,
            "project_scope": project_scope,
            "empty_payload": _project_no_linked_documents_payload(
                request_id=str(ce_body.get("request_id") or ""),
                project_scope=project_scope,
            ),
        }

    prompt_context = str(scope_context.get("prompt_context") or "").strip()
    if prompt_context:
        if explicit_document_ids:
            prompt_context = (
                f"{prompt_context}\n"
                "Additional explicitly selected documents are also allowed for this question."
            )
        ce_body["query"] = (
            f"{prompt_context}\n\nUser question:\n{request.query.strip()}"
        )

    return {
        "document_ids": document_ids,
        "project_scope": project_scope,
    }
