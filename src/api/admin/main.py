"""
Lambda handler for Admin endpoints.

Handles: list businesses, stats, status changes, user management, bulk ops.
All routes require admin role.
"""

from src.api._shared import (
    handle_errors, require_admin,
    parse_body, get_query_params, get_path_param,
    ok, error_response,
)


@handle_errors
def handler(event, context, request_id=""):
    """Admin Lambda — dispatches by method + path."""
    from container import get_container
    from exceptions import register_business_exceptions
    register_business_exceptions()

    c = get_container()
    method = event.get("httpMethod", "GET")
    path = event.get("path", "")
    body = parse_body(event)
    pp = event.get("pathParameters") or {}
    qp = get_query_params(event)

    user = require_admin(event, c.auth_service)

    # GET /v1/admin/businesses
    if method == "GET" and "/admin/businesses" in path and "stats" not in path:
        page = int(qp.get("page", 1))
        ps = min(int(qp.get("page_size", 20)), 100)
        result = c.profile_service.list_businesses(
            status=qp.get("status"), domain=qp.get("domain"),
            city=qp.get("city"), search=qp.get("search"),
            page=page, page_size=ps,
            sort_by=qp.get("sort_by", "created_at"),
            sort_order=qp.get("sort_order", "desc"),
        )
        return ok({"success": True, "data": result}, request_id)

    # GET /v1/admin/businesses/stats
    if method == "GET" and path.endswith("/businesses/stats"):
        return ok(c.profile_service.get_statistics(), request_id)

    # POST /v1/admin/businesses/{id}/status
    if method == "POST" and "/status" in path:
        bid = pp.get("business_id", "")
        from models.requests import ChangeStatusRequest
        from models.business import BusinessStatus
        req = ChangeStatusRequest(new_status=BusinessStatus(body.get("new_status")), reason=body.get("reason"))
        resp = c.status_service.change_status(bid, req)
        if not resp:
            return error_response(404, "NOT_FOUND", "Business not found", request_id)
        return ok({"success": True, "data": resp.model_dump() if hasattr(resp, "model_dump") else resp}, request_id)

    # GET /v1/admin/users
    if method == "GET" and path.endswith("/admin/users"):
        page = int(qp.get("page", 1))
        ps = min(int(qp.get("page_size", 20)), 100)
        users, total = c.user_repo.list_users(
            role=qp.get("role"), status=qp.get("status"),
            search=qp.get("search"), page=page, page_size=ps,
        )
        items = [{
            "user_id": d.get("_id") or d.get("user_id"),
            "email": d.get("email"), "name": d.get("name"),
            "phone": d.get("phone"), "role": d.get("role"),
            "status": d.get("status"), "business_id": d.get("business_id"),
            "is_verified": d.get("is_verified", False),
            "created_at": d.get("created_at"), "last_login": d.get("last_login"),
        } for d in users]
        tp = (total + ps - 1) // ps
        return ok({"success": True, "data": {
            "users": items,
            "pagination": {"page": page, "limit": ps, "total": total, "total_pages": tp},
        }}, request_id)

    # DELETE /v1/admin/businesses/{id}
    if method == "DELETE" and "/admin/businesses/" in path:
        bid = pp.get("business_id", "")
        if not c.profile_service.delete_profile(bid):
            return error_response(404, "NOT_FOUND", "Business not found", request_id)
        return ok({"success": True, "message": f"Business {bid} deleted"}, request_id)

    return error_response(404, "NOT_FOUND", "Route not found", request_id)
