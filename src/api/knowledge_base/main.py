"""
Lambda handler for Knowledge Base endpoints.

Handles: CRUD, resolve (internal for Context Engine), style extraction, toggle, stats.
"""

from src.api._shared import (
    handle_errors, authenticate, require_auth, require_business,
    parse_body, get_query_params, get_path_param,
    ok, created, error_response,
)
from security.internal_service_auth import InternalServiceAuthError, require_internal_service_request


@handle_errors
def handler(event, context, request_id=""):
    """KB Lambda — dispatches by method + path."""
    from container import get_container
    from exceptions import register_business_exceptions
    register_business_exceptions()

    c = get_container()
    kb = c.knowledge_base_service
    method = event.get("httpMethod", "GET")
    path = event.get("path", "")
    body = parse_body(event)
    pp = event.get("pathParameters") or {}
    qp = get_query_params(event)

    # ── Internal routes (service-to-service shared-key auth) ──────

    # POST /v1/business/{id}/knowledge-base/resolve
    if method == "POST" and "/knowledge-base/resolve" in path:
        try:
            require_internal_service_request(event.get("headers") or {}, settings=c.settings)
        except InternalServiceAuthError:
            return error_response(401, "UNAUTHORIZED", "Unauthorized", request_id)

        bid = pp.get("business_id", "")
        from models.kb_requests import KBResolveRequest
        req = KBResolveRequest(**body)
        result = kb.resolve_for_context(
            business_id=bid, domain=req.domain, subdomain=req.subdomain,
            project_id=req.project_id, document_id=req.document_id,
            active_tools=req.active_tools, token_budget=req.token_budget,
            entry_ids=req.entry_ids, auto_apply_only=req.auto_apply_only,
            entry_types=req.entry_types, max_entries=req.max_entries,
        )
        return ok({"success": True, "data": result}, request_id)

    # POST /v1/business/{id}/knowledge-base/track-usage
    if method == "POST" and "/knowledge-base/track-usage" in path:
        try:
            require_internal_service_request(event.get("headers") or {}, settings=c.settings)
        except InternalServiceAuthError:
            return error_response(401, "UNAUTHORIZED", "Unauthorized", request_id)

        kb.track_usage(body.get("entry_ids", []))
        return ok({"success": True}, request_id)

    # ── User routes (authenticated) ───────────────────────────────

    user = require_auth(event, c.auth_service)
    bid = require_business(user)
    uid = user.get("sub")

    # POST /v1/businesses/me/knowledge-base
    if method == "POST" and path.endswith("/me/knowledge-base"):
        from models.kb_requests import CreateKBEntryRequest
        try:
            result = kb.create_entry(bid, uid, CreateKBEntryRequest(**body).model_dump())
            return created({"success": True, "message": "Knowledge base entry created!", "data": result}, request_id)
        except ValueError as e:
            return error_response(400, "KB_ERROR", str(e), request_id)

    # GET /v1/businesses/me/knowledge-base
    if method == "GET" and path.endswith("/me/knowledge-base"):
        result = kb.list_entries(
            business_id=bid, entry_type=qp.get("entry_type"), scope=qp.get("scope"),
            is_active=qp.get("is_active") == "true" if qp.get("is_active") else None,
            search=qp.get("search"), page=int(qp.get("page", 1)),
            page_size=min(int(qp.get("page_size", 20)), 50),
            sort_by=qp.get("sort_by", "updated_at"), sort_order=qp.get("sort_order", "desc"),
        )
        return ok({"success": True, "data": result}, request_id)

    # GET /v1/businesses/me/knowledge-base/stats
    if method == "GET" and "/knowledge-base/stats" in path:
        return ok({"success": True, "data": kb.get_stats(bid)}, request_id)

    # POST /v1/businesses/me/knowledge-base/extract-style
    if method == "POST" and "/extract-style" in path:
        try:
            result = kb.extract_style(body.get("document_text", ""), body.get("document_title", "Uploaded Document"))
            return ok({"success": True, "data": result}, request_id)
        except ValueError as e:
            status = 502 if ("unavailable" in str(e) or "timed out" in str(e)) else 400
            return error_response(status, "STYLE_EXTRACTION_FAILED", str(e), request_id)

    # POST /v1/businesses/me/knowledge-base/{id}/toggle
    if method == "POST" and "/toggle" in path:
        eid = get_path_param(event, "entry_id", "knowledge-base")
        result = kb.toggle_entry(eid, bid)
        if not result:
            return error_response(404, "NOT_FOUND", "KB entry not found", request_id)
        msg = "enabled" if result.get("is_active") else "disabled"
        return ok({"success": True, "message": f"Entry {msg}!", "data": result}, request_id)

    # GET /v1/businesses/me/knowledge-base/{id}
    if method == "GET" and "/knowledge-base/" in path and "stats" not in path:
        eid = get_path_param(event, "entry_id", "knowledge-base")
        entry = kb.get_entry(eid, bid)
        if not entry:
            return error_response(404, "NOT_FOUND", "KB entry not found", request_id)
        return ok({"success": True, "data": entry}, request_id)

    # PUT /v1/businesses/me/knowledge-base/{id}
    if method == "PUT" and "/knowledge-base/" in path:
        eid = get_path_param(event, "entry_id", "knowledge-base")
        from models.kb_requests import UpdateKBEntryRequest
        data = UpdateKBEntryRequest(**body).model_dump(exclude_none=True)
        if not data:
            return error_response(400, "EMPTY_UPDATE", "No fields to update", request_id)
        result = kb.update_entry(eid, bid, data)
        if not result:
            return error_response(404, "NOT_FOUND", "KB entry not found", request_id)
        return ok({"success": True, "message": "Entry updated!", "data": result}, request_id)

    # DELETE /v1/businesses/me/knowledge-base/{id}
    if method == "DELETE" and "/knowledge-base/" in path:
        eid = get_path_param(event, "entry_id", "knowledge-base")
        if not kb.delete_entry(eid, bid):
            return error_response(404, "NOT_FOUND", "KB entry not found", request_id)
        return ok({"success": True, "message": "Entry deleted"}, request_id)

    return error_response(404, "NOT_FOUND", "Route not found", request_id)
