"""
Lambda handler for Documents + Projects endpoints.

Handles: upload, list, get, delete, search documents; list/create/delete projects; storage usage.
"""

from src.api._shared import (
    handle_errors, require_auth, require_business,
    parse_body, get_query_params, get_path_param,
    ok, created, error_response,
)


@handle_errors
def handler(event, context, request_id=""):
    """Documents Lambda — dispatches by method + path."""
    from container import get_container
    from exceptions import register_business_exceptions
    register_business_exceptions()

    c = get_container()
    method = event.get("httpMethod", "GET")
    path = event.get("path", "")
    body = parse_body(event)
    pp = event.get("pathParameters") or {}
    qp = get_query_params(event)

    user = require_auth(event, c.auth_service)
    bid = require_business(user)

    doc_svc = c.document_service
    proj_svc = c.project_service

    # GET /v1/businesses/me/documents
    if method == "GET" and path.endswith("/me/documents"):
        page = int(qp.get("page", 1))
        ps = min(int(qp.get("page_size", 20)), 50)
        return ok({"success": True, "data": doc_svc.list_documents(bid, page=page, page_size=ps)}, request_id)

    # GET /v1/businesses/me/documents/search
    if method == "GET" and "/documents/search" in path:
        q = qp.get("q", "")
        if len(q) < 2:
            return error_response(400, "VALIDATION_ERROR", "Search query must be at least 2 characters", request_id)
        return ok({"success": True, "data": doc_svc.search_documents(bid, q)}, request_id)

    # GET /v1/businesses/me/documents/{id}/parsed
    if method == "GET" and "/parsed" in path:
        did = get_path_param(event, "document_id", "documents")
        content = doc_svc.get_parsed_content(did, bid)
        if content is None:
            return error_response(404, "NOT_FOUND", "Parsed content not found", request_id)
        return ok({"success": True, "data": {"content": content}}, request_id)

    # GET /v1/businesses/me/documents/{id}
    if method == "GET" and "/documents/" in path and "parsed" not in path and "search" not in path:
        did = get_path_param(event, "document_id", "documents")
        doc = doc_svc.get_document(did, bid)
        if not doc:
            return error_response(404, "NOT_FOUND", "Document not found", request_id)
        return ok({"success": True, "data": doc}, request_id)

    # DELETE /v1/businesses/me/documents/{id}
    if method == "DELETE" and "/documents/" in path:
        did = get_path_param(event, "document_id", "documents")
        if not doc_svc.delete_document(did, bid):
            return error_response(404, "NOT_FOUND", "Document not found", request_id)
        return ok({"success": True, "message": "Document deleted"}, request_id)

    # GET /v1/businesses/me/projects/with-documents
    if method == "GET" and "/projects/with-documents" in path:
        return ok({"success": True, "data": proj_svc.list_projects_with_documents(bid)}, request_id)

    # POST /v1/businesses/me/projects
    if method == "POST" and path.endswith("/me/projects"):
        result = proj_svc.create_project(bid, name=body.get("name", ""), description=body.get("description", ""), tags=body.get("tags", []))
        return created({"success": True, "data": result}, request_id)

    # DELETE /v1/businesses/me/projects/{id}
    if method == "DELETE" and "/projects/" in path:
        pid = get_path_param(event, "project_id", "projects")
        try:
            if not proj_svc.delete_project(pid, bid):
                return error_response(404, "NOT_FOUND", "Project not found", request_id)
        except ValueError as e:
            return error_response(400, "CANNOT_DELETE", str(e), request_id)
        return ok({"success": True, "message": "Project deleted"}, request_id)

    # GET /v1/businesses/me/storage
    if method == "GET" and path.endswith("/me/storage"):
        return ok({"success": True, "data": doc_svc.get_storage_usage(bid)}, request_id)

    return error_response(404, "NOT_FOUND", "Route not found", request_id)
