"""
Lambda handler for Chat Session endpoints.

Handles: list, get, create, update, delete, sync.
Dual-path counterpart of api/v1/user/session_routes.py.
Both shells call ChatSessionService for all business logic.
"""

from src.api._shared import (
    handle_errors, require_auth, require_business,
    parse_body, get_query_params, get_path_param,
    ok, created, error_response,
)


@handle_errors
def handler(event, context, request_id=""):
    from container import get_container
    from exceptions import register_business_exceptions
    register_business_exceptions()

    c = get_container()
    svc = c.chat_session_service
    method = event.get("httpMethod", "GET")
    path = event.get("path", "")
    body = parse_body(event)
    qp = get_query_params(event)

    user = require_auth(event, c.auth_service)
    bid = require_business(user)
    uid = user.get("sub")

    # ── POST /v1/sessions/sync ────────────────────────────────────
    if method == "POST" and path.endswith("/sessions/sync"):
        from models.chat_session import SaveSessionRequest
        sessions = [SaveSessionRequest(**s) for s in (body if isinstance(body, list) else [])]
        synced = svc.sync_sessions(bid, uid, sessions)
        return ok({"success": True, "message": f"Synced {synced} sessions", "synced_count": synced}, request_id)

    # ── POST /v1/sessions ─────────────────────────────────────────
    if method == "POST" and (path.endswith("/sessions") or path.endswith("/sessions/")):
        title = body.get("title", "New Chat")
        session = svc.create_session(bid, uid, title=title)
        return created({"success": True, "session": session}, request_id)

    # ── GET /v1/sessions ──────────────────────────────────────────
    if method == "GET" and (path.endswith("/sessions") or path.endswith("/sessions/")):
        limit = min(int(qp.get("limit", 20)), 50)
        page = max(int(qp.get("page", 1)), 1)
        document_id = qp.get("document_id")
        result = svc.list_sessions(bid, uid, document_id=document_id, limit=limit, page=page)
        sessions_out = [
            {
                "id": s["session_id"],
                "title": s["title"],
                "message_count": s["message_count"],
                "last_message_preview": s.get("last_message_preview"),
                "created_at": s["created_at"],
                "updated_at": s["updated_at"],
                "document_id": s.get("document_id"),
            }
            for s in result["sessions"]
        ]
        return ok({"success": True, "sessions": sessions_out, "total": result["total"]}, request_id)

    # ── GET /v1/sessions/{id} ─────────────────────────────────────
    if method == "GET" and "/sessions/" in path:
        session_id = _extract_session_id(path, event.get("pathParameters") or {})
        if not session_id:
            return error_response(400, "MISSING_SESSION_ID", "session_id is required", request_id)
        session = svc.get_session(session_id, bid, uid)
        if not session:
            return error_response(404, "NOT_FOUND", "Session not found", request_id)
        return ok({"success": True, "session": session}, request_id)

    # ── PUT /v1/sessions/{id} ─────────────────────────────────────
    if method == "PUT" and "/sessions/" in path:
        session_id = _extract_session_id(path, event.get("pathParameters") or {})
        if not session_id:
            return error_response(400, "MISSING_SESSION_ID", "session_id is required", request_id)
        from models.chat_session import SaveSessionRequest
        req = SaveSessionRequest(**body)
        session = svc.save_session(
            session_id=session_id,
            business_id=bid,
            user_id=uid,
            title=req.title,
            messages=req.messages,
            created_at=req.created_at,
            document_id=req.document_id,
        )
        return ok({"success": True, "session": session}, request_id)

    # ── DELETE /v1/sessions/{id} ──────────────────────────────────
    if method == "DELETE" and "/sessions/" in path:
        session_id = _extract_session_id(path, event.get("pathParameters") or {})
        if not session_id:
            return error_response(400, "MISSING_SESSION_ID", "session_id is required", request_id)
        if not svc.delete_session(session_id, bid, uid):
            return error_response(404, "NOT_FOUND", "Session not found", request_id)
        return ok({"success": True, "message": "Session deleted"}, request_id)

    return error_response(404, "NOT_FOUND", "Route not found", request_id)


def _extract_session_id(path: str, path_parameters: dict) -> str:
    """Extract session_id from API Gateway pathParameters or URL path."""
    for key in ("session_id", "proxy"):
        value = path_parameters.get(key)
        if key == "session_id" and value:
            return str(value)
        if key == "proxy" and value:
            parts = str(value).strip("/").split("/")
            if parts:
                return parts[0]
    # Fallback: parse from path /v1/sessions/{id}
    parts = path.rstrip("/").split("/sessions/")
    if len(parts) > 1:
        segment = parts[-1].split("/")[0]
        if segment and segment != "sync":
            return segment
    return ""
