"""
Lambda handler for Business endpoints.

Handles: register business, get/update profile, tools config, analytics,
         tool catalog, custom tools, tool requests, tool categories.
"""

import asyncio

from src.api._shared import (
    handle_errors, require_auth, require_business,
    parse_body, get_query_params,
    ok, created, error_response, from_service_result,
    ForbiddenError,
)


@handle_errors
def handler(event, context, request_id=""):
    """Business Lambda — dispatches by method + path."""
    from container import get_container
    from exceptions import register_business_exceptions
    register_business_exceptions()

    c = get_container()
    method = event.get("httpMethod", "GET")
    path = event.get("path", "")
    body = parse_body(event)
    qp = get_query_params(event)

    user = require_auth(event, c.auth_service)

    # POST /v1/businesses/register
    if method == "POST" and path.endswith("/businesses/register"):
        return _register(c, user, body, request_id)

    bid = require_business(user)

    # GET /v1/businesses/me
    if method == "GET" and path.endswith("/businesses/me"):
        p = c.profile_service.get_profile(bid)
        if not p:
            return error_response(404, "NOT_FOUND", "Business not found", request_id)
        return ok({"success": True, "data": p.model_dump() if hasattr(p, "model_dump") else p}, request_id)

    # PUT /v1/businesses/me
    if method == "PUT" and path.endswith("/businesses/me"):
        from models.requests import UpdateBusinessRequest
        p = c.profile_service.update_profile(bid, UpdateBusinessRequest(**body))
        if not p:
            return error_response(404, "NOT_FOUND", "Business not found", request_id)
        return ok({"success": True, "data": p.model_dump() if hasattr(p, "model_dump") else p}, request_id)

    # GET /v1/businesses/me/tools
    if method == "GET" and path.endswith("/businesses/me/tools"):
        t = c.tool_service.get_tools(bid)
        if not t:
            return error_response(404, "NOT_FOUND", "Business not found", request_id)
        return ok({"success": True, "data": t.model_dump() if hasattr(t, "model_dump") else t}, request_id)

    # POST /v1/businesses/me/tools
    if method == "POST" and path.endswith("/businesses/me/tools"):
        from models.requests import ToolConfigRequest
        t = c.tool_service.update_tools(bid, ToolConfigRequest(**body))
        if not t:
            return error_response(404, "NOT_FOUND", "Business not found", request_id)
        return ok({"success": True, "data": t.model_dump() if hasattr(t, "model_dump") else t}, request_id)

    # ── Custom Tools CRUD ─────────────────────────────────────────────
    if "/custom-tools" in path:
        return _custom_tools(c, method, path, body, user, bid, request_id)

    # ── Tool Catalog ──────────────────────────────────────────────────
    if "/tool-catalog" in path:
        return _tool_catalog(c, method, path, qp, bid, request_id)

    # ── Tool Categories ───────────────────────────────────────────────
    if method == "GET" and path.endswith("/tool-categories"):
        cats = c.custom_tool_service.get_categories() if hasattr(c, "custom_tool_service") else ["search", "analysis", "generation", "lookup", "info"]
        return ok({"success": True, "data": cats}, request_id)

    return error_response(404, "NOT_FOUND", "Route not found", request_id)


def _custom_tools(c, method, path, body, user, bid, request_id):
    """Dispatch custom tool CRUD routes."""
    svc = c.custom_tool_service

    # POST /v1/businesses/me/custom-tools
    if method == "POST" and path.endswith("/custom-tools"):
        _ensure_authoring_enabled()
        from models.requests import CreateCustomToolRequest
        req = CreateCustomToolRequest(**body)
        vertical = "all"
        profile = c.profile_service.get_profile(bid)
        if profile:
            vertical = getattr(profile, "domain", "all") or "all"
        result = svc.create_tool(
            business_id=bid, user_id=user["sub"], vertical=vertical, data=req.model_dump(),
        )
        return created({"success": True, "message": "Tool created successfully!", "data": result}, request_id)

    # GET /v1/businesses/me/custom-tools
    if method == "GET" and path.endswith("/custom-tools"):
        tools = svc.list_tools(bid)
        return ok({"success": True, "data": tools, "total": len(tools)}, request_id)

    # Extract tool_id from path: /custom-tools/{tool_id}[/toggle]
    tool_id = _extract_custom_tool_id(path)
    if not tool_id:
        return error_response(404, "NOT_FOUND", "Route not found", request_id)

    # POST /v1/businesses/me/custom-tools/{tool_id}/toggle
    if method == "POST" and path.endswith("/toggle"):
        _ensure_authoring_enabled()
        result = svc.toggle_tool(tool_id, bid)
        if not result:
            return error_response(404, "NOT_FOUND", "Tool not found", request_id)
        status_msg = "enabled" if result.get("enabled") else "disabled"
        return ok({"success": True, "message": f"Tool {status_msg}!", "data": result}, request_id)

    # GET /v1/businesses/me/custom-tools/{tool_id}
    if method == "GET":
        result = svc.get_tool(tool_id, bid)
        if not result:
            return error_response(404, "NOT_FOUND", "Custom tool not found", request_id)
        return ok({"success": True, "data": result}, request_id)

    # PUT /v1/businesses/me/custom-tools/{tool_id}
    if method == "PUT":
        _ensure_authoring_enabled()
        from models.requests import UpdateCustomToolRequest
        req = UpdateCustomToolRequest(**body)
        update_data = req.model_dump(exclude_none=True)
        if not update_data:
            return error_response(400, "EMPTY_UPDATE", "No fields to update", request_id)
        result = svc.update_tool(tool_id, bid, update_data)
        if not result:
            return error_response(404, "NOT_FOUND", "Custom tool not found or not owned by your business", request_id)
        return ok({"success": True, "message": "Tool updated successfully!", "data": result}, request_id)

    # DELETE /v1/businesses/me/custom-tools/{tool_id}
    if method == "DELETE":
        _ensure_authoring_enabled()
        deleted = svc.delete_tool(tool_id, bid)
        if not deleted:
            return error_response(404, "NOT_FOUND", "Custom tool not found or not owned by your business", request_id)
        return ok({"success": True, "message": "Tool deleted"}, request_id)

    return error_response(404, "NOT_FOUND", "Route not found", request_id)


def _ensure_authoring_enabled():
    """Reject custom-tool mutations unless the deployment explicitly enables them."""
    from config.settings import get_settings
    if not get_settings().is_custom_tool_authoring_enabled:
        raise ForbiddenError()


def _tool_catalog(c, method, path, qp, bid, request_id):
    """Dispatch tool catalog routes."""
    if method != "GET":
        return error_response(404, "NOT_FOUND", "Route not found", request_id)

    # GET /v1/businesses/me/tool-catalog/{slug}
    parts = path.rstrip("/").split("/tool-catalog/")
    if len(parts) > 1 and parts[1]:
        slug = parts[1].split("/")[0]
        tool = c.tool_catalog_service.get_tool_details(bid, slug) if hasattr(c, "tool_catalog_service") else None
        if not tool:
            return error_response(404, "NOT_FOUND", "Tool not found", request_id)
        return ok({"success": True, "tool": tool}, request_id)

    # GET /v1/businesses/me/tool-catalog
    category = qp.get("category")
    catalog = c.tool_catalog_service.get_catalog(bid, category=category) if hasattr(c, "tool_catalog_service") else {"tools": [], "total_available": 0, "total_locked": 0}
    return ok({"success": True, **catalog}, request_id)


def _extract_custom_tool_id(path: str) -> str:
    """Extract tool_id from /custom-tools/{tool_id}[/toggle]."""
    parts = path.rstrip("/").split("/custom-tools/")
    if len(parts) < 2 or not parts[1]:
        return ""
    segment = parts[1].split("/")[0]
    return segment if segment and segment != "toggle" else ""


def _register(c, user, body, request_id):
    """Handle business registration — special case: no business_id required."""
    if user.get("business_id"):
        return error_response(400, "BUSINESS_EXISTS", "You already have a registered business", request_id)

    from models.requests import RegisterBusinessRequest
    req = RegisterBusinessRequest(**body)
    resp = asyncio.get_event_loop().run_until_complete(c.registration_service.register(req))

    c.user_repo.link_business(user["sub"], resp.business_id)
    updated = c.user_repo.get_by_id(user["sub"])
    c.project_service.create_default_project(resp.business_id)

    at = c.auth_service._create_access_token(updated)
    rt, _ = c.auth_service._create_refresh_token(updated)

    return created({
        "success": True,
        "message": "Welcome! Your business is ready. Start using AI tools now.",
        "data": {
            "business_id": resp.business_id, "status": "active", "next_step": "dashboard",
            "access_token": at, "refresh_token": rt, "token_type": "Bearer",
        },
    }, request_id)
