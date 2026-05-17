"""Best-effort query turn persistence for successful CE responses."""

from __future__ import annotations

from typing import Any, Dict, Optional

from shared_layer.logging import StructuredLogger

from models.query.schemas import QueryProxyRequest

logger = StructuredLogger.get_logger("business-service.query-proxy")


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
