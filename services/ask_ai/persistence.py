"""Best-effort query turn persistence for successful CE responses."""

from __future__ import annotations

from typing import Any, Dict, Optional

from shared_layer.logging import StructuredLogger

from models.ask_ai.schemas import AskAiRequest

logger = StructuredLogger.get_logger("business-service.ask-ai-proxy")


def _persist_successful_query_turn(
    *,
    dependencies: Any,
    request: "AskAiRequest",
    ce_body: Dict[str, Any],
    payload: Dict[str, Any],
    business_id: str,
    user_id: Optional[str],
) -> Dict[str, Any]:
    """Best-effort server-side chat persistence for successful query responses."""
    if not user_id:
        return {"persisted": False, "reason": "missing_user_id"}
    service = getattr(dependencies, "chat_session_service", None)
    if service is None:
        return {"persisted": False, "reason": "missing_chat_session_service"}

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    filters = ce_body.get("filters") if isinstance(ce_body.get("filters"), dict) else {}
    document_ids = filters.get("document_ids") if isinstance(filters.get("document_ids"), list) else []
    origin = getattr(request.selected_context, "origin", None) if request.selected_context else None
    surface = "document_chat" if origin == "document_chat" else "ask_ai"
    document_id = filters.get("document_id") or (document_ids[0] if document_ids else None)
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
            document_id=document_id if surface == "document_chat" else None,
            session_scope=data.get("active_context"),
            surface=surface,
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
        return outcome
    except Exception as exc:
        logger.warning(
            "Query turn persistence failed",
            business_id=business_id,
            user_id=user_id,
            session_id=ce_body.get("session_id") or request.session_id,
            request_id=ce_body.get("request_id"),
            error_type=type(exc).__name__,
        )
        return {"persisted": False, "reason": "persistence_error"}
