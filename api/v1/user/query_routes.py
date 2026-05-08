"""
AI Query Proxy Routes.

Proxies query requests to Context Engine. This route exists so the frontend
can call through the Business Service instead of reaching Context Engine
directly. Production timeout behavior is controlled by the deployed front door:
HTTP API stacks must keep this proxy timeout below the edge deadline, while
REST API stacks may opt into a longer explicit integration timeout.

POST /v1/query → Context Engine /v1/context-engine
"""

import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.auth.dependencies import get_current_user
from api.v1.business_mode.dependencies import BusinessModeScope, get_business_mode_bundle
from api.v1.business_mode.enums import ActionKey
from api.v1.business_mode.guards import check_entitlement, record_entitled_usage
from config.settings import get_settings
from container import get_container

logger = StructuredLogger.get_logger("business-service.query-proxy")

router = APIRouter(prefix="/query", tags=["ai-query"])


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


def _resolve_single_document_scope(container, business_id: str, ce_body: Dict[str, Any]) -> None:
    """
    Translate a single UI-selected filename into a strict document_id filter.

    The frontend often knows the filename but not the canonical document_id. We
    resolve that once at the Business Service boundary so CE/MCP retrieval stays
    document-scoped without guessing.
    """
    if (ce_body.get("filters") or {}).get("document_id"):
        return
    document_filenames = ce_body.get("document_filenames") or []
    unique_filenames = [
        name
        for name in dict.fromkeys(str(filename).strip() for filename in document_filenames if str(filename).strip())
    ]
    if len(unique_filenames) != 1:
        return
    filename = unique_filenames[0]
    matches = container.document_repo.search_by_filename(business_id, filename, limit=5)
    exact_matches = [doc for doc in matches if str(doc.get("filename", "")).strip().lower() == filename.lower()]
    if len(exact_matches) != 1:
        return
    document_id = exact_matches[0].get("document_id") or exact_matches[0].get("_id")
    if not document_id:
        return
    filters = dict(ce_body.get("filters") or {})
    filters["document_id"] = str(document_id)
    ce_body["filters"] = filters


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
            session_id=request.session_id,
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
            session_id=request.session_id,
            request_id=ce_body.get("request_id"),
            persisted=outcome.get("persisted"),
            reason=outcome.get("reason"),
        )
    except Exception as exc:
        logger.warning(
            "Query turn persistence failed",
            business_id=business_id,
            user_id=user_id,
            session_id=request.session_id,
            request_id=ce_body.get("request_id"),
            error_type=type(exc).__name__,
        )


class QueryProxyRequest(BaseModel):
    """Proxy request — most fields forwarded as-is to Context Engine."""

    request_id: Optional[str] = None
    query: str = Field(..., min_length=1, description="User query")
    session_id: Optional[str] = None
    domain: Optional[str] = None
    tier: Optional[str] = None
    active_tools: Optional[list] = None
    document_filenames: Optional[list] = None
    response_mode: Optional[str] = "auto"
    data_type: Optional[str] = None
    idempotency_key: Optional[str] = Field(None, max_length=100, description="Client-generated retry correlation key")
    filters: Optional[Dict[str, Any]] = None
    metadata: Optional[Dict[str, Any]] = None
    debug: bool = False


@router.post(
    "", summary="Execute AI query", description="Proxies query to Context Engine with authenticated business context."
)
@api_handler()
async def execute_query(
    request: QueryProxyRequest,
    current_user: dict = Depends(get_current_user),
):
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(status_code=404, detail={"code": "NO_BUSINESS", "message": "Register a business first"})

    import httpx

    settings = get_settings()
    container = get_container()
    business_mode_scope = BusinessModeScope.from_user(current_user, business_id=business_id)
    check_entitlement(action_key=ActionKey.QUERY.value, scope=business_mode_scope)
    ce_url = f"{settings.context_engine_url}/v1/context-engine"

    # Build CE request — inject auth context, don't trust client
    ce_body = request.model_dump(exclude_none=True)
    if request.idempotency_key:
        metadata = dict(ce_body.get("metadata") or {})
        metadata["idempotency_key"] = request.idempotency_key
        metadata["idempotency_key_present"] = True
        ce_body["metadata"] = metadata
    ce_body["business_id"] = business_id
    user_id = current_user.get("id") or current_user.get("sub")
    ce_body["user_id"] = user_id
    ce_body["request_id"] = request.request_id or f"proxy_{business_id}_{request.session_id or 'nosess'}"
    business = container.business_repo.get_by_id(business_id)
    if business and getattr(business, "domain", None):
        ce_body["domain"] = business.domain
    if business:
        plan_code, _, _, _ = get_business_mode_bundle().entitlement_service.resolve_effective_plan(
            business_id,
            user_id=business_mode_scope.user_id,
            legacy_plan=getattr(business, "plan", None),
        )
        ce_body["tier"] = _ce_tier_from_plan(plan_code.value)
    _resolve_single_document_scope(container, business_id, ce_body)
    document_scoped = bool((ce_body.get("filters") or {}).get("document_id") or ce_body.get("document_filenames"))
    request_started = time.perf_counter()

    try:
        async with httpx.AsyncClient(timeout=settings.context_engine_query_timeout_seconds) as client:
            resp = await client.post(ce_url, json=ce_body, headers=settings.context_engine_auth_headers)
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
                    logger.info(
                        "Context Engine query completed",
                        status=resp.status_code,
                        business_id=business_id,
                        session_id=request.session_id,
                        request_id=ce_body.get("request_id"),
                        duration_ms=duration_ms,
                        document_scoped=document_scoped,
                        **counts,
                    )
                    if document_scoped and counts["tool_count"] > 0 and counts["source_count"] == 0:
                        logger.warning(
                            "Context Engine document-scoped response missing source refs",
                            business_id=business_id,
                            session_id=request.session_id,
                            request_id=ce_body.get("request_id"),
                            duration_ms=duration_ms,
                            document_scoped=True,
                            **counts,
                        )
                    _persist_successful_query_turn(
                        container=container,
                        request=request,
                        ce_body=ce_body,
                        payload=payload,
                        business_id=business_id,
                        user_id=user_id,
                    )
                    record_entitled_usage(
                        action_key=ActionKey.QUERY.value,
                        scope=business_mode_scope,
                        metadata={
                            "request_id": ce_body.get("request_id"),
                            "session_id": request.session_id,
                            "document_scoped": document_scoped,
                        },
                    )
                return JSONResponse(status_code=resp.status_code, content=payload, headers=headers)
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
            raise HTTPException(
                status_code=resp.status_code, detail={"code": "CE_ERROR", "message": "AI processing failed"}
            )
    except httpx.TimeoutException:
        duration_ms = round((time.perf_counter() - request_started) * 1000, 2)
        logger.warning(
            "Context Engine query timed out",
            business_id=business_id,
            session_id=request.session_id,
            request_id=ce_body.get("request_id"),
            timeout_seconds=settings.context_engine_query_timeout_seconds,
            duration_ms=duration_ms,
            document_scoped=document_scoped,
        )
        raise HTTPException(
            status_code=504, detail={"code": "CE_TIMEOUT", "message": "AI processing timed out. Please try again."}
        )
    except HTTPException:
        raise
    except Exception as e:
        duration_ms = round((time.perf_counter() - request_started) * 1000, 2)
        logger.error(
            "Context Engine proxy failed",
            error=str(e),
            business_id=business_id,
            session_id=request.session_id,
            request_id=ce_body.get("request_id"),
            duration_ms=duration_ms,
            document_scoped=document_scoped,
        )
        raise HTTPException(
            status_code=502, detail={"code": "CE_UNAVAILABLE", "message": "AI service temporarily unavailable"}
        )


@router.get(
    "/session/{session_id}/summary",
    summary="Get AI session summary",
    description="Proxies session summary lookup to Context Engine without exposing CE credentials to the browser.",
)
@api_handler()
async def get_session_summary(
    session_id: str,
    current_user: dict = Depends(get_current_user),
):
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(status_code=404, detail={"code": "NO_BUSINESS", "message": "Register a business first"})

    import httpx

    settings = get_settings()
    ce_url = f"{settings.context_engine_url}/v1/context-engine/session/{session_id}/summary"

    try:
        async with httpx.AsyncClient(timeout=settings.context_engine_session_summary_timeout_seconds) as client:
            resp = await client.get(
                ce_url,
                params={
                    "business_id": business_id,
                    "user_id": current_user.get("id") or current_user.get("sub"),
                },
                headers=settings.context_engine_auth_headers,
            )
            headers = _proxy_trace_headers(resp.headers)
            if resp.status_code == 200:
                return JSONResponse(status_code=200, content=resp.json(), headers=headers)
            logger.warning(
                "Context Engine session summary error",
                status=resp.status_code,
                payload_length=len(resp.text or ""),
                business_id=business_id,
                session_id=session_id,
            )
            raise HTTPException(
                status_code=resp.status_code, detail={"code": "CE_ERROR", "message": "Could not load session summary"}
            )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=504, detail={"code": "CE_TIMEOUT", "message": "Session summary timed out. Please try again."}
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Context Engine session summary proxy failed", error=str(e), business_id=business_id, session_id=session_id
        )
        raise HTTPException(
            status_code=502, detail={"code": "CE_UNAVAILABLE", "message": "AI service temporarily unavailable"}
        )
