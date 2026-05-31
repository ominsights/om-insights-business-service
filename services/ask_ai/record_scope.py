"""Trusted generic record-context helpers for Ask AI.

Ask AI treats matters, projects, engagements, audits, and future record types
as the same product primitive: a selected business record. Business Service
resolves that primitive before Context Engine sees the request. The active
session scope pipeline lives in ``services.ask_ai.session_scope``; this module
contains only the shared record-resolution pieces.
"""

from __future__ import annotations

from typing import Any, Dict

from services.ask_ai.document_scope import (
    _normalize_document_ids,
    _retrieval_ready_documents,
)
from services.ask_ai.record_context import (
    record_scope_metadata_from_context,
)
from services.ask_ai.types import (
    SCOPE_MODE_EMPTY_RECORD,
    AskAiProxyServiceError,
)
from services.verticals.contracts import RecordScopeResolutionError
from services.verticals.dispatch.record_scope import build_record_scope_context

WORKSPACE_PROJECT_KIND = "project"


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


def _resolve_record_scope_context(
    *,
    business_id: str,
    selector: dict[str, str],
    dependencies: Any | None,
    scope_context_builder: Any | None,
) -> dict[str, Any]:
    if selector["kind"] == WORKSPACE_PROJECT_KIND:
        return _build_project_record_ask_context(dependencies, business_id, selector["id"])

    builder = scope_context_builder or build_record_scope_context
    try:
        return builder(scope_type=selector["kind"], business_id=business_id, record_id=selector["id"])
    except RecordScopeResolutionError as exc:
        raise AskAiProxyServiceError(
            exc.status_code,
            {"code": exc.code, "message": exc.message, "status": exc.status},
        ) from exc


def _build_project_record_ask_context(dependencies: Any | None, business_id: str, project_id: str) -> Dict[str, Any]:
    """Resolve a workspace project into the same context shape verticals return."""
    if dependencies is None:
        raise AskAiProxyServiceError(
            500,
            {"code": "QUERY_PROXY_MISCONFIGURED", "message": "Ask AI proxy is not configured"},
        )
    project = dependencies.project_repo.find_by_id(project_id, business_id)
    if not project:
        raise AskAiProxyServiceError(
            404,
            {
                "code": "PROJECT_NOT_FOUND",
                "message": "This project is not available for this workspace.",
            },
        )

    all_documents = dependencies.document_repo.find_by_project(project_id, business_id)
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
