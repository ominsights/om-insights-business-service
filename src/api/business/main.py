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

    return error_response(404, "NOT_FOUND", "Route not found", request_id)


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
