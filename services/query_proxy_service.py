"""Business Service orchestration for the AI query proxy.

The HTTP route should only authenticate, call this service, and serialize the
result. This service owns the trusted CE request body, record scoping, document
ownership checks, chat-turn persistence, entitlement usage, and CE timeout/error
observability.
"""

import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

import httpx
from shared_layer.logging import StructuredLogger

from config.settings import get_settings
from container import get_container
from exceptions import EntitlementDeniedException
from models.business_mode.enums import ActionKey
from models.query.schemas import QueryProxyRequest
from services.verticals.record_scope_resolvers import (
    RecordScopeResolutionError,
    build_record_scope_context,
)

logger = StructuredLogger.get_logger("business-service.query-proxy")

MATTER_CHAT_SESSION_PREFIX = "matter_chat_"
PROJECT_CHAT_SESSION_PREFIX = "project_chat_"
EXPLICIT_DOCUMENT_SCOPE_ORIGINS = {
    "selected_document",
    "document_chat",
    "explicit_user_selection",
    "explicit_document",
}
SUPPORTED_RECORD_SCOPE_KINDS = {"matter", "project"}


@dataclass(frozen=True)
class QueryProxyResult:
    """Transport-neutral response data for the FastAPI route to serialize."""

    status_code: int
    content: Dict[str, Any]
    headers: Dict[str, str] | None = None


class QueryProxyServiceError(Exception):
    """Typed service error that routes convert into HTTP exceptions."""

    def __init__(
        self,
        status_code: int,
        detail: Dict[str, Any],
        headers: Dict[str, str] | None = None,
    ):
        self.status_code = status_code
        self.detail = detail
        self.headers = headers
        super().__init__(str(detail.get("code") or status_code))


@dataclass(frozen=True)
class QueryProxyIdentity:
    """Trusted caller context needed for CE proxying and entitlement checks."""

    business_id: str
    entitlement_user_id: str | None
    ce_user_id: str | None
    user_role: str
    user: dict[str, Any]

    @classmethod
    def from_user(
        cls, current_user: dict[str, Any], *, business_id: str
    ) -> "QueryProxyIdentity":
        return cls(
            business_id=business_id,
            entitlement_user_id=current_user.get("sub")
            or current_user.get("user_id")
            or current_user.get("id"),
            ce_user_id=current_user.get("id") or current_user.get("sub"),
            user_role=current_user.get("role") or "owner",
            user=current_user,
        )


def _ce_tier_from_plan(plan: Optional[str]) -> str:
    """Normalize Business.plan values into CE tier labels."""
    normalized = (plan or "").strip().lower()
    if normalized == "enterprise":
        return "enterprise"
    if normalized in {"professional", "pro", "chambers"}:
        return "pro"
    return "free"


def _proxy_trace_headers(source_headers: Any) -> Dict[str, str]:
    trace_id = source_headers.get("X-Trace-ID") or source_headers.get("X-Trace-Id")
    return {"X-Trace-ID": trace_id} if trace_id else {}


def _resolve_single_document_scope(
    container, business_id: str, ce_body: Dict[str, Any]
) -> None:
    """
    Translate a single explicitly selected filename into a strict document_id filter.

    Passive uploaded-document inventories must never become scope. A filename is
    trusted only when the caller marks the origin as an explicit document choice.
    """
    if (ce_body.get("filters") or {}).get("document_id"):
        return
    metadata = (
        ce_body.get("metadata") if isinstance(ce_body.get("metadata"), dict) else {}
    )
    origin = str(metadata.get("document_scope_origin") or "").strip().lower()
    if origin not in EXPLICIT_DOCUMENT_SCOPE_ORIGINS:
        ce_body.pop("document_filenames", None)
        return
    document_filenames = ce_body.get("document_filenames") or []
    unique_filenames = [
        name
        for name in dict.fromkeys(
            str(filename).strip()
            for filename in document_filenames
            if str(filename).strip()
        )
    ]
    if len(unique_filenames) != 1:
        return
    filename = unique_filenames[0]
    matches = container.document_repo.search_by_filename(business_id, filename, limit=5)
    exact_matches = [
        doc
        for doc in matches
        if str(doc.get("filename", "")).strip().lower() == filename.lower()
    ]
    if len(exact_matches) != 1:
        return
    document_id = exact_matches[0].get("document_id") or exact_matches[0].get("_id")
    if not document_id:
        return
    filters = dict(ce_body.get("filters") or {})
    filters["document_id"] = str(document_id)
    ce_body["filters"] = filters


def _matter_chat_session_id(matter_id: str) -> str:
    return f"{MATTER_CHAT_SESSION_PREFIX}{matter_id}"


def _project_chat_session_id(project_id: str) -> str:
    return f"{PROJECT_CHAT_SESSION_PREFIX}{project_id}"


def _normalize_string_values(values: Any) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        raw_values = [values]
    else:
        try:
            raw_values = list(values)
        except TypeError:
            raw_values = [values]
    return [
        value
        for value in dict.fromkeys(
            str(item).strip()
            for item in raw_values
            if item is not None and str(item).strip()
        )
    ]


def _normalize_document_ids(values: Any) -> list[str]:
    return _normalize_string_values(values)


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


def _trusted_explicit_document_ids(
    container: Any | None, business_id: str, ce_body: Dict[str, Any]
) -> list[str]:
    metadata = (
        ce_body.get("metadata") if isinstance(ce_body.get("metadata"), dict) else {}
    )
    origin = str(metadata.get("document_scope_origin") or "").strip().lower()
    if origin not in EXPLICIT_DOCUMENT_SCOPE_ORIGINS:
        return []

    filters = ce_body.get("filters") if isinstance(ce_body.get("filters"), dict) else {}
    candidate_ids = _normalize_document_ids(
        [
            filters.get("document_id"),
            *(
                filters.get("document_ids")
                if isinstance(filters.get("document_ids"), list)
                else []
            ),
        ]
    )
    if not candidate_ids:
        return []

    container_for_docs = container or get_container()
    document_repo = getattr(container_for_docs, "document_repo", None)
    if document_repo is None:
        return []

    try:
        if hasattr(document_repo, "find_by_ids"):
            owned_documents = document_repo.find_by_ids(business_id, candidate_ids)
        else:
            owned_documents = [
                document_repo.find_by_id(document_id, business_id)
                for document_id in candidate_ids
            ]
    except Exception as exc:
        logger.warning(
            "explicit_document_scope_validation_failed",
            business_id=business_id,
            error=str(exc),
        )
        return []

    owned_ids = {
        str(document.get("document_id") or document.get("_id") or "").strip()
        for document in owned_documents or []
        if isinstance(document, dict)
        and str(document.get("document_id") or document.get("_id") or "").strip()
    }
    return [document_id for document_id in candidate_ids if document_id in owned_ids]


def _retrieval_ready_documents(documents: list[dict]) -> list[dict]:
    return [
        document
        for document in documents
        if str(document.get("status") or "").lower() in {"processed", "completed"}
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

    scope_context = _build_project_record_ask_context(
        container or get_container(), business_id, project_id
    )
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


def _safe_ce_error_code(payload: Any) -> str:
    """Extract a non-sensitive CE error code without assuming one error shape."""
    if not isinstance(payload, dict):
        return "UNKNOWN"
    error = payload.get("error")
    if isinstance(error, dict):
        return str(error.get("code") or payload.get("error_code") or "UNKNOWN")[:80]
    if payload.get("error_code"):
        return str(payload.get("error_code"))[:80]
    if isinstance(error, str) and error:
        return "CE_ERROR"
    return "UNKNOWN"


def _ce_response_counts(payload: Any) -> Dict[str, int]:
    """Return safe, machine-readable CE response counts for observability."""
    if not isinstance(payload, dict):
        return {"source_count": 0, "tool_count": 0, "warning_count": 0}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    return {
        "source_count": len(data.get("sources") or []),
        "tool_count": len(data.get("tools_used") or []),
        "warning_count": len(data.get("execution_warnings") or []),
    }


def _persist_successful_query_turn(
    *,
    container: Any,
    request: "QueryProxyRequest",
    ce_body: Dict[str, Any],
    payload: Dict[str, Any],
    business_id: str,
    user_id: Optional[str],
) -> None:
    """Best-effort server-side chat persistence for successful query responses."""
    if not user_id:
        return
    service = getattr(container, "chat_session_service", None)
    if service is None:
        return

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    filters = ce_body.get("filters") if isinstance(ce_body.get("filters"), dict) else {}
    try:
        outcome = service.record_query_turn(
            session_id=ce_body.get("session_id") or request.session_id,
            business_id=business_id,
            user_id=user_id,
            query=request.query,
            response_payload=payload,
            request_id=ce_body.get("request_id"),
            trace_id=data.get("trace_id"),
            idempotency_key=request.idempotency_key,
            selected_tools=ce_body.get("active_tools") or [],
            document_id=filters.get("document_id"),
        )
        logger.info(
            "Query turn persistence outcome",
            business_id=business_id,
            user_id=user_id,
            session_id=ce_body.get("session_id") or request.session_id,
            request_id=ce_body.get("request_id"),
            persisted=outcome.get("persisted"),
            reason=outcome.get("reason"),
        )
    except Exception as exc:
        logger.warning(
            "Query turn persistence failed",
            business_id=business_id,
            user_id=user_id,
            session_id=ce_body.get("session_id") or request.session_id,
            request_id=ce_body.get("request_id"),
            error_type=type(exc).__name__,
        )


class QueryProxyService:
    """Coordinates authenticated browser query requests with Context Engine."""

    def __init__(
        self,
        *,
        settings: Any | None = None,
        container: Any | None = None,
        scope_context_builder: Any | None = None,
    ):
        self.settings = settings or get_settings()
        self.container = container or get_container()
        self.scope_context_builder = scope_context_builder or build_record_scope_context

    def _check_query_entitlement(
        self,
        identity: QueryProxyIdentity,
        *,
        metadata: dict[str, Any] | None,
    ) -> None:
        idempotency_key = (
            str((metadata or {}).get("idempotency_key") or "").strip() or None
        )
        decision = self.container.business_mode_entitlement_service.can_perform(
            business_id=identity.business_id,
            user_id=identity.entitlement_user_id,
            user_role=identity.user_role,
            action_key=ActionKey.QUERY.value,
            metadata=metadata,
        )
        if not decision.allowed:
            raise EntitlementDeniedException(decision.denial_detail())
        rate_decision = (
            self.container.business_mode_rate_limit_service.check_and_increment(
                business_id=identity.business_id,
                user_id=identity.entitlement_user_id,
                action_key=ActionKey.QUERY.value,
                plan_code=decision.current_plan,
                idempotency_key=idempotency_key,
            )
        )
        if not rate_decision.allowed:
            raise QueryProxyServiceError(
                429,
                rate_decision.denial_detail(),
                headers={"Retry-After": str(rate_decision.retry_after_seconds)},
            )

    def _record_query_usage(
        self,
        identity: QueryProxyIdentity,
        *,
        metadata: dict[str, Any] | None,
    ) -> None:
        plan_code, _, _, _ = (
            self.container.business_mode_entitlement_service.resolve_effective_plan(
                identity.business_id,
                user_id=identity.entitlement_user_id,
            )
        )
        self.container.business_mode_usage_service.record_usage(
            business_id=identity.business_id,
            user_id=identity.entitlement_user_id,
            action_key=ActionKey.QUERY.value,
            plan_code=plan_code,
            metadata=metadata,
        )

    async def execute_query(
        self,
        *,
        request: QueryProxyRequest,
        identity: QueryProxyIdentity,
    ) -> QueryProxyResult:
        """Execute one CE query with server-owned scoping and accounting."""
        if not identity.business_id:
            raise QueryProxyServiceError(
                404, {"code": "NO_BUSINESS", "message": "Register a business first"}
            )

        business_id = identity.business_id
        query_usage_metadata = (
            {"idempotency_key": request.idempotency_key}
            if request.idempotency_key
            else None
        )
        self._check_query_entitlement(identity, metadata=query_usage_metadata)
        ce_url = f"{self.settings.context_engine_url}/v1/context-engine"

        # Build CE request from trusted server context; client-supplied tenant fields are ignored.
        ce_body = request.model_dump(exclude_none=True)
        _ensure_supported_record_scope(request)
        ce_body.pop("record_scope", None)
        if request.idempotency_key:
            metadata = dict(ce_body.get("metadata") or {})
            metadata["idempotency_key"] = request.idempotency_key
            metadata["idempotency_key_present"] = True
            ce_body["metadata"] = metadata
        ce_body["business_id"] = business_id
        ce_body["user_id"] = identity.ce_user_id
        business = self.container.business_repo.get_by_id(business_id)
        if business and getattr(business, "domain", None):
            ce_body["domain"] = business.domain
        if business:
            plan_code, _, _, _ = (
                self.container.business_mode_entitlement_service.resolve_effective_plan(
                    business_id,
                    user_id=identity.entitlement_user_id,
                    legacy_plan=getattr(business, "plan", None),
                )
            )
            ce_body["tier"] = _ce_tier_from_plan(plan_code.value)
        _resolve_single_document_scope(self.container, business_id, ce_body)
        matter_scope_result = _apply_matter_record_scope(
            business_id=business_id,
            request=request,
            ce_body=ce_body,
            container=self.container,
            scope_context_builder=self.scope_context_builder,
        )
        project_scope_result = (
            _apply_project_record_scope(
                business_id=business_id,
                request=request,
                ce_body=ce_body,
                container=self.container,
            )
            if not matter_scope_result
            else None
        )
        scoped_record_result = matter_scope_result or project_scope_result
        ce_body["request_id"] = request.request_id or (
            f"proxy_{business_id}_{ce_body.get('session_id') or request.session_id or 'nosess'}"
        )
        if scoped_record_result and scoped_record_result.get("empty_payload"):
            empty_payload = scoped_record_result["empty_payload"]
            empty_payload["data"]["request_id"] = ce_body["request_id"]
            _persist_successful_query_turn(
                container=self.container,
                request=request,
                ce_body=ce_body,
                payload=empty_payload,
                business_id=business_id,
                user_id=identity.ce_user_id,
            )
            self._record_query_usage(
                identity,
                metadata={
                    **(
                        {"idempotency_key": request.idempotency_key}
                        if request.idempotency_key
                        else {}
                    ),
                    "request_id": ce_body.get("request_id"),
                    "session_id": ce_body.get("session_id") or request.session_id,
                    "matter_scoped": bool(matter_scope_result),
                    "project_scoped": bool(project_scope_result),
                    "document_scoped": True,
                    "linked_document_count": 0,
                },
            )
            return QueryProxyResult(status_code=200, content=empty_payload)

        filters = ce_body.get("filters") or {}
        document_scoped = bool(
            filters.get("document_id")
            or filters.get("document_ids")
            or ce_body.get("document_filenames")
        )
        request_started = time.perf_counter()

        try:
            async with httpx.AsyncClient(
                timeout=self.settings.effective_context_engine_query_timeout_seconds
            ) as client:
                resp = await client.post(
                    ce_url,
                    json=ce_body,
                    headers=self.settings.context_engine_auth_headers,
                )
                duration_ms = round((time.perf_counter() - request_started) * 1000, 2)
                headers = _proxy_trace_headers(resp.headers)
                try:
                    payload = resp.json()
                except ValueError:
                    payload = None
                if payload is not None:
                    counts = _ce_response_counts(payload)
                    if resp.status_code != 200:
                        logger.warning(
                            "Context Engine error",
                            status=resp.status_code,
                            ce_error_code=_safe_ce_error_code(payload),
                            payload_length=len(resp.text or ""),
                            business_id=business_id,
                            session_id=request.session_id,
                            request_id=ce_body.get("request_id"),
                            duration_ms=duration_ms,
                            document_scoped=document_scoped,
                            **counts,
                        )
                    else:
                        if matter_scope_result:
                            _append_matter_scope_metadata(
                                payload, matter_scope_result.get("matter_scope") or {}
                            )
                        if project_scope_result:
                            _append_project_scope_metadata(
                                payload, project_scope_result.get("project_scope") or {}
                            )
                        logger.info(
                            "Context Engine query completed",
                            status=resp.status_code,
                            business_id=business_id,
                            session_id=ce_body.get("session_id") or request.session_id,
                            request_id=ce_body.get("request_id"),
                            duration_ms=duration_ms,
                            document_scoped=document_scoped,
                            **counts,
                        )
                        if (
                            document_scoped
                            and counts["tool_count"] > 0
                            and counts["source_count"] == 0
                        ):
                            logger.warning(
                                "Context Engine document-scoped response missing source refs",
                                business_id=business_id,
                                session_id=ce_body.get("session_id")
                                or request.session_id,
                                request_id=ce_body.get("request_id"),
                                duration_ms=duration_ms,
                                document_scoped=True,
                                **counts,
                            )
                        _persist_successful_query_turn(
                            container=self.container,
                            request=request,
                            ce_body=ce_body,
                            payload=payload,
                            business_id=business_id,
                            user_id=identity.ce_user_id,
                        )
                        self._record_query_usage(
                            identity,
                            metadata={
                                **(
                                    {"idempotency_key": request.idempotency_key}
                                    if request.idempotency_key
                                    else {}
                                ),
                                "request_id": ce_body.get("request_id"),
                                "session_id": ce_body.get("session_id")
                                or request.session_id,
                                "document_scoped": document_scoped,
                                "matter_scoped": bool(matter_scope_result),
                                "project_scoped": bool(project_scope_result),
                            },
                        )
                    return QueryProxyResult(
                        status_code=resp.status_code, content=payload, headers=headers
                    )

                logger.warning(
                    "Context Engine returned non-JSON payload",
                    status=resp.status_code,
                    payload_length=len(resp.text or ""),
                    business_id=business_id,
                    session_id=request.session_id,
                    request_id=ce_body.get("request_id"),
                    duration_ms=duration_ms,
                    document_scoped=document_scoped,
                )
                raise QueryProxyServiceError(
                    resp.status_code,
                    {"code": "CE_ERROR", "message": "AI processing failed"},
                )
        except httpx.TimeoutException:
            duration_ms = round((time.perf_counter() - request_started) * 1000, 2)
            logger.warning(
                "Context Engine query timed out",
                business_id=business_id,
                session_id=request.session_id,
                request_id=ce_body.get("request_id"),
                timeout_seconds=self.settings.effective_context_engine_query_timeout_seconds,
                duration_ms=duration_ms,
                document_scoped=document_scoped,
            )
            raise QueryProxyServiceError(
                504,
                {
                    "code": "CE_TIMEOUT",
                    "message": "AI processing timed out. Please try again.",
                },
            ) from None
        except QueryProxyServiceError:
            raise
        except Exception as exc:
            duration_ms = round((time.perf_counter() - request_started) * 1000, 2)
            logger.error(
                "Context Engine proxy failed",
                error=str(exc),
                business_id=business_id,
                session_id=request.session_id,
                request_id=ce_body.get("request_id"),
                duration_ms=duration_ms,
                document_scoped=document_scoped,
            )
            raise QueryProxyServiceError(
                502,
                {
                    "code": "CE_UNAVAILABLE",
                    "message": "AI service temporarily unavailable",
                },
            ) from exc

    async def get_session_summary(
        self,
        *,
        session_id: str,
        identity: QueryProxyIdentity,
    ) -> QueryProxyResult:
        """Proxy a CE session-summary lookup without exposing CE credentials."""
        if not identity.business_id:
            raise QueryProxyServiceError(
                404, {"code": "NO_BUSINESS", "message": "Register a business first"}
            )

        ce_url = f"{self.settings.context_engine_url}/v1/context-engine/session/{session_id}/summary"
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.context_engine_session_summary_timeout_seconds
            ) as client:
                resp = await client.get(
                    ce_url,
                    params={
                        "business_id": identity.business_id,
                        "user_id": identity.ce_user_id,
                    },
                    headers=self.settings.context_engine_auth_headers,
                )
                headers = _proxy_trace_headers(resp.headers)
                if resp.status_code == 200:
                    return QueryProxyResult(
                        status_code=200, content=resp.json(), headers=headers
                    )
                logger.warning(
                    "Context Engine session summary error",
                    status=resp.status_code,
                    payload_length=len(resp.text or ""),
                    business_id=identity.business_id,
                    session_id=session_id,
                )
                raise QueryProxyServiceError(
                    resp.status_code,
                    {"code": "CE_ERROR", "message": "Could not load session summary"},
                )
        except httpx.TimeoutException:
            raise QueryProxyServiceError(
                504,
                {
                    "code": "CE_TIMEOUT",
                    "message": "Session summary timed out. Please try again.",
                },
            ) from None
        except QueryProxyServiceError:
            raise
        except Exception as exc:
            logger.error(
                "Context Engine session summary proxy failed",
                error=str(exc),
                business_id=identity.business_id,
                session_id=session_id,
            )
            raise QueryProxyServiceError(
                502,
                {
                    "code": "CE_UNAVAILABLE",
                    "message": "AI service temporarily unavailable",
                },
            ) from exc
