"""
Lambda handler for Business endpoints.

Handles: register business, get/update profile, tools config, analytics,
         tool catalog, custom tools, tool requests, tool categories.
"""

import asyncio

from src.api._shared import (handle_errors, require_auth, require_business, parse_body, get_query_params, ok, created,
                             error_response, ForbiddenError, )


@handle_errors
def handler(event, context, request_id=""):
	"""Business Lambda — dispatches by method + path."""
	from container import get_container
	from exceptions import register_business_exceptions
	register_business_exceptions()
	
	c=get_container()
	method=event.get("httpMethod", "GET")
	path=event.get("path", "")
	body=parse_body(event)
	qp=get_query_params(event)
	
	user=require_auth(event, c.auth_service)
	
	# POST /v1/businesses/register
	if method=="POST" and path.endswith("/businesses/register"):
		return _register(c, user, body, request_id)

	# GET /v1/businesses/domain-catalog — auth required, business not required
	if method=="GET" and path.endswith("/businesses/domain-catalog"):
		from services.domain_catalog_service import get_domain_catalog
		return ok({"success": True, "data": get_domain_catalog()}, request_id)
	
	bid=require_business(user)
	
	# GET /v1/businesses/me
	if method=="GET" and path.endswith("/businesses/me"):
		p=c.profile_service.get_profile(bid)
		if not p:
			return error_response(404, "NOT_FOUND", "Business not found", request_id)
		return ok({"success": True, "data": p.model_dump() if hasattr(p, "model_dump") else p}, request_id)
	
	# PUT /v1/businesses/me
	if method=="PUT" and path.endswith("/businesses/me"):
		from models.requests import UpdateBusinessRequest
		p=c.profile_service.update_profile(bid, UpdateBusinessRequest(**body))
		if not p:
			return error_response(404, "NOT_FOUND", "Business not found", request_id)
		return ok({"success": True, "data": p.model_dump() if hasattr(p, "model_dump") else p}, request_id)
	
	# GET /v1/businesses/me/tools
	if method=="GET" and path.endswith("/businesses/me/tools"):
		t=c.tool_service.get_tools(bid)
		if not t:
			return error_response(404, "NOT_FOUND", "Business not found", request_id)
		return ok({"success": True, "data": t.model_dump() if hasattr(t, "model_dump") else t}, request_id)
	
	# POST /v1/businesses/me/tools
	if method=="POST" and path.endswith("/businesses/me/tools"):
		from models.requests import ToolConfigRequest
		t=c.tool_service.update_tools(bid, ToolConfigRequest(**body))
		if not t:
			return error_response(404, "NOT_FOUND", "Business not found", request_id)
		return ok({"success": True, "data": t.model_dump() if hasattr(t, "model_dump") else t}, request_id)
	
	# ── Custom Tool Drafts ────────────────────────────────────────────
	if "/custom-tool-drafts" in path:
		return _custom_tool_drafts(c, method, path, body, user, bid, request_id)

	# ── Custom Tools CRUD ─────────────────────────────────────────────
	if "/custom-tools" in path:
		return _custom_tools(c, method, path, body, user, bid, request_id)
	
	# ── Tool Catalog ──────────────────────────────────────────────────
	if "/tool-catalog" in path:
		return _tool_catalog(c, method, path, qp, bid, request_id)
	
	# ── Tool Categories ───────────────────────────────────────────────
	if method=="GET" and path.endswith("/tool-categories"):
		cats=c.custom_tool_service.get_categories() if hasattr(c, "custom_tool_service") else ["search", "analysis",
																							   "generation", "lookup",
																							   "info"]
		return ok({"success": True, "data": cats}, request_id)
	
	return error_response(404, "NOT_FOUND", "Route not found", request_id)


def _custom_tool_drafts(c, method, path, body, user, bid, request_id):
	"""Dispatch custom tool draft routes."""
	from services.custom_tool_service import CustomToolValidationFailed

	svc=c.custom_tool_service

	if method=="GET" and path.endswith("/custom-tool-drafts"):
		drafts=svc.list_drafts(bid)
		return ok({"success": True, "data": drafts, "total": len(drafts)}, request_id)

	if method=="POST" and path.endswith("/custom-tool-drafts"):
		_ensure_authoring_enabled()
		from models.custom_tools import CreateCustomToolDraftRequest
		req=CreateCustomToolDraftRequest(**body)
		result=svc.create_draft(
			business_id=bid,
			user_id=user["sub"],
			payload=req.payload.model_dump(exclude_none=True),
			source_tool_id=req.source_tool_id,
		)
		return created({"success": True, "message": "Draft saved", "data": result}, request_id)

	draft_id=_extract_custom_tool_draft_id(path)
	if not draft_id:
		return error_response(404, "NOT_FOUND", "Route not found", request_id)

	if method=="GET":
		result=svc.get_draft(draft_id, bid)
		if not result:
			return error_response(404, "NOT_FOUND", "Custom tool draft not found", request_id)
		return ok({"success": True, "data": result}, request_id)

	if method=="PUT":
		_ensure_authoring_enabled()
		from models.custom_tools import UpdateCustomToolDraftRequest
		req=UpdateCustomToolDraftRequest(**body)
		result=svc.update_draft(draft_id, bid, req.payload.model_dump(exclude_none=True))
		if not result:
			return error_response(404, "NOT_FOUND", "Custom tool draft not found", request_id)
		return ok({"success": True, "message": "Draft saved", "data": result}, request_id)

	if method=="POST" and path.endswith("/validate"):
		result=svc.validate_draft(draft_id, bid)
		if result is None:
			return error_response(404, "NOT_FOUND", "Custom tool draft not found", request_id)
		return ok({"success": True, "data": result}, request_id)

	if method=="POST" and path.endswith("/publish"):
		_ensure_authoring_enabled()
		profile=c.profile_service.get_profile(bid)
		vertical=getattr(profile, "domain", "all") if profile else "all"
		business_plan=getattr(profile, "plan", "starter") if profile else "starter"
		try:
			result=svc.publish_draft(draft_id, bid, user["sub"], vertical, business_plan)
		except CustomToolValidationFailed as exc:
			return error_response(
				400,
				"CUSTOM_TOOL_VALIDATION_FAILED",
				str(exc),
				request_id,
				details={"validation": exc.validation.model_dump()},
			)
		except ValueError as exc:
			return error_response(400, "INVALID_CUSTOM_TOOL_DRAFT", str(exc), request_id)
		return created({"success": True, "message": "Tool published successfully!", "data": result}, request_id)

	if method=="DELETE":
		_ensure_authoring_enabled()
		deleted=svc.delete_draft(draft_id, bid)
		if not deleted:
			return error_response(404, "NOT_FOUND", "Custom tool draft not found", request_id)
		return ok({"success": True, "message": "Draft deleted"}, request_id)

	return error_response(404, "NOT_FOUND", "Route not found", request_id)


def _custom_tools(c, method, path, body, user, bid, request_id):
	"""Dispatch custom tool CRUD routes."""
	from config.settings import get_settings
	from services.custom_tool_service import CustomToolValidationFailed

	svc=c.custom_tool_service
	profile=c.profile_service.get_profile(bid)
	business_plan=getattr(profile, "plan", "starter") if profile else "starter"

	if method=="POST" and path.endswith("/custom-tools"):
		_ensure_authoring_enabled()
		from models.requests import CreateCustomToolRequest
		req=CreateCustomToolRequest(**body)
		vertical="all"
		if profile:
			vertical=getattr(profile, "domain", "all") or "all"
		try:
			result=svc.create_tool(
				business_id=bid,
				user_id=user["sub"],
				vertical=vertical,
				data=req.model_dump(),
				business_plan=business_plan,
			)
		except CustomToolValidationFailed as exc:
			return error_response(
				400,
				"CUSTOM_TOOL_VALIDATION_FAILED",
				str(exc),
				request_id,
				details={"validation": exc.validation.model_dump()},
			)
		return created({"success": True, "message": "Tool created successfully!", "data": result}, request_id)
	
	# GET /v1/businesses/me/custom-tools
	if method=="GET" and path.endswith("/custom-tools"):
		tools=svc.list_tools(bid)
		limit=svc.get_tool_limit(business_plan)
		total=len(tools)
		return ok(
			{
				"success": True,
				"data": tools,
				"total": total,
				"limit": limit,
				"remaining": None if limit is None else max(limit - total, 0),
				"authoring_enabled": get_settings().is_custom_tool_authoring_enabled,
				"business_tier": _tool_tier_from_plan(business_plan),
			},
			request_id,
		)
	
	# Extract tool_id from path: /custom-tools/{tool_id}[/toggle]
	tool_id=_extract_custom_tool_id(path)
	if not tool_id:
		return error_response(404, "NOT_FOUND", "Route not found", request_id)
	
	# POST /v1/businesses/me/custom-tools/{tool_id}/toggle
	if method=="POST" and path.endswith("/toggle"):
		_ensure_authoring_enabled()
		try:
			result=svc.toggle_tool(tool_id, bid)
		except CustomToolValidationFailed as exc:
			return error_response(
				400,
				"CUSTOM_TOOL_VALIDATION_FAILED",
				str(exc),
				request_id,
				details={"validation": exc.validation.model_dump()},
			)
		if not result:
			return error_response(404, "NOT_FOUND", "Tool not found", request_id)
		status_msg="enabled" if result.get("enabled") else "disabled"
		return ok({"success": True, "message": f"Tool {status_msg}!", "data": result}, request_id)
	
	# GET /v1/businesses/me/custom-tools/{tool_id}
	if method=="GET":
		result=svc.get_tool(tool_id, bid)
		if not result:
			return error_response(404, "NOT_FOUND", "Custom tool not found", request_id)
		return ok({"success": True, "data": result}, request_id)
	
	# PUT /v1/businesses/me/custom-tools/{tool_id}
	if method=="PUT":
		_ensure_authoring_enabled()
		from models.requests import UpdateCustomToolRequest
		req=UpdateCustomToolRequest(**body)
		update_data=req.model_dump(exclude_none=True)
		if not update_data:
			return error_response(400, "EMPTY_UPDATE", "No fields to update", request_id)
		try:
			result=svc.update_tool(tool_id, bid, update_data)
		except CustomToolValidationFailed as exc:
			return error_response(
				400,
				"CUSTOM_TOOL_VALIDATION_FAILED",
				str(exc),
				request_id,
				details={"validation": exc.validation.model_dump()},
			)
		if not result:
			return error_response(404, "NOT_FOUND", "Custom tool not found or not owned by your business", request_id)
		return ok({"success": True, "message": "Tool updated successfully!", "data": result}, request_id)
	
	# DELETE /v1/businesses/me/custom-tools/{tool_id}
	if method=="DELETE":
		_ensure_authoring_enabled()
		deleted=svc.delete_tool(tool_id, bid)
		if not deleted:
			return error_response(404, "NOT_FOUND", "Custom tool not found or not owned by your business", request_id)
		return ok({"success": True, "message": "Tool deleted"}, request_id)
	
	return error_response(404, "NOT_FOUND", "Route not found", request_id)


def _ensure_authoring_enabled():
	"""Reject custom-tool mutations unless the deployment explicitly enables them."""
	from config.settings import get_settings
	if not get_settings().is_custom_tool_authoring_enabled:
		raise ForbiddenError()


def _tool_tier_from_plan(plan: str | None) -> str:
	"""Normalize Business.plan values into tool-tier labels."""
	normalized=(plan or "").strip().lower()
	if normalized=="enterprise":
		return "enterprise"
	if normalized in {"professional", "pro"}:
		return "pro"
	return "free"


def _is_tier_available(tool_tier: str | None, user_tier: str) -> bool:
	"""Return whether a tool tier is available to the current business plan."""
	tier_hierarchy={
		"free": {"free"},
		"pro": {"free", "pro"},
		"enterprise": {"free", "pro", "enterprise"},
	}
	return (tool_tier or "free") in tier_hierarchy.get(user_tier, {"free"})


def _tool_requires_document(tool: dict) -> bool:
	"""Return whether a tool should prompt for user-selected document context."""
	if "requires_document" in tool:
		return bool(tool.get("requires_document"))
	requires=tool.get("requires") or []
	return bool(tool.get("use_document_context")) or "evidence_chunks" in requires


def _tool_catalog(c, method, path, qp, bid, request_id):
	"""Dispatch tool catalog routes."""
	if method!="GET":
		return error_response(404, "NOT_FOUND", "Route not found", request_id)

	profile=c.profile_service.get_profile(bid)
	if not profile:
		return error_response(404, "BUSINESS_NOT_FOUND", "Business not found", request_id)

	business_domain=getattr(profile, "domain", "all") or "all"
	business_tier=_tool_tier_from_plan(getattr(profile, "plan", "starter"))
	mcp_db=c.mongodb.client["mcp-server"]
	tools_collection=mcp_db["tools"]
	
	# GET /v1/businesses/me/tool-catalog/{slug}
	parts=path.rstrip("/").split("/tool-catalog/")
	if len(parts) > 1 and parts[1]:
		slug=parts[1].split("/")[0]
		tool=tools_collection.find_one(
			{
				"slug": slug,
				"enabled": True,
				"$or": [
					{"created_by": "system", "vertical": {"$in": [business_domain, "all"]}},
					{"business_id": bid, "created_by": {"$ne": "system"}},
				],
			}
		)
		if not tool:
			return error_response(404, "NOT_FOUND", "Tool not found", request_id)
		is_available=tool.get("created_by") != "system" or _is_tier_available(tool.get("tier", "free"), business_tier)
		return ok(
			{
				"success": True,
				"tool": {
					"tool_id": tool.get("_id", ""),
					"name": tool.get("name", ""),
					"slug": tool.get("slug", ""),
					"description": tool.get("description", ""),
					"short_description": tool.get("short_description", ""),
					"category": tool.get("category", ""),
					"tier": tool.get("tier", "free"),
					"icon": tool.get("icon", "tool"),
					"is_featured": tool.get("is_featured", False),
					"available": is_available,
					"enabled": tool.get("enabled", True),
					"tags": tool.get("tags", []),
					"input_schema": tool.get("input_schema", {}),
					"output_schema": tool.get("output_schema", {}),
					"source": "custom" if tool.get("created_by") != "system" else "system",
					"requires_document": _tool_requires_document(tool),
					"use_document_context": tool.get("use_document_context", bool(tool.get("requires"))),
					"input_contract": tool.get("input_contract", {}),
					"requires": tool.get("requires", []),
					"provides": tool.get("provides", []),
					"output_artifacts": tool.get("output_artifacts", {}),
					"contract_role": tool.get("contract_role", "producer"),
					"selection_visibility": tool.get("selection_visibility", "auto_selectable"),
					"timeout_class": tool.get("timeout_class", "standard"),
					"side_effect": tool.get("side_effect", "read"),
					"implementation_type": tool.get("implementation_type", tool.get("implementation", {}).get("type", "native")),
					"analytics": {
						"total_executions": tool.get("analytics", {}).get("total_executions", 0),
						"success_rate": tool.get("analytics", {}).get("success_rate", 0),
						"avg_latency_ms": tool.get("analytics", {}).get("avg_latency_ms", 0),
					},
				},
			},
			request_id,
		)
	
	# GET /v1/businesses/me/tool-catalog
	category=qp.get("category")
	query={"enabled": True}
	if category:
		query["category"]=category
	query["$or"]=[
		{"created_by": "system", "vertical": {"$in": [business_domain, "all"]}},
		{"business_id": bid, "created_by": {"$ne": "system"}},
	]
	cursor=tools_collection.find(query).sort("display_order", 1)
	tools=[]
	available_count=0
	locked_count=0
	for doc in cursor:
		is_custom=doc.get("created_by") != "system"
		tool_tier=doc.get("tier", "free")
		is_available=is_custom or _is_tier_available(tool_tier, business_tier)
		tools.append(
			{
				"tool_id": doc.get("_id", ""),
				"name": doc.get("name", ""),
				"slug": doc.get("slug", ""),
				"description": doc.get("description", ""),
				"short_description": doc.get("short_description", ""),
				"category": doc.get("category", ""),
				"tier": tool_tier,
				"icon": doc.get("icon", "tool"),
				"is_featured": doc.get("is_featured", False),
				"available": is_available,
				"enabled": doc.get("enabled", True),
				"tags": doc.get("tags", []),
				"source": "custom" if is_custom else "system",
				"requires_document": _tool_requires_document(doc),
				"contract_role": doc.get("contract_role", "producer"),
				"selection_visibility": doc.get("selection_visibility", "auto_selectable"),
				"side_effect": doc.get("side_effect"),
				"implementation_type": doc.get("implementation_type", doc.get("implementation", {}).get("type")),
			}
		)
		if is_available:
			available_count+=1
		else:
			locked_count+=1
	return ok(
		{
			"success": True,
			"tools": tools,
			"business_tier": business_tier,
			"business_domain": business_domain,
			"total_available": available_count,
			"total_locked": locked_count,
		},
		request_id,
	)


def _extract_custom_tool_id(path: str) -> str:
	"""Extract tool_id from /custom-tools/{tool_id}[/toggle]."""
	parts=path.rstrip("/").split("/custom-tools/")
	if len(parts) < 2 or not parts[1]:
		return ""
	segment=parts[1].split("/")[0]
	return segment if segment and segment!="toggle" else ""


def _extract_custom_tool_draft_id(path: str) -> str:
	"""Extract draft_id from /custom-tool-drafts/{draft_id}[/action]."""
	parts=path.rstrip("/").split("/custom-tool-drafts/")
	if len(parts) < 2 or not parts[1]:
		return ""
	segment=parts[1].split("/")[0]
	return segment if segment not in {"validate", "publish"} else ""


def _register(c, user, body, request_id):
	"""Handle business registration — special case: no business_id required."""
	if user.get("business_id"):
		return error_response(400, "BUSINESS_EXISTS", "You already have a registered business", request_id)
	
	from models.requests import RegisterBusinessRequest
	req=RegisterBusinessRequest(**body)
	resp=asyncio.get_event_loop().run_until_complete(c.registration_service.register(req))
	
	c.user_repo.link_business(user["sub"], resp.business_id)
	updated=c.user_repo.get_by_id(user["sub"])
	c.project_service.create_default_project(resp.business_id)
	
	at=c.auth_service._create_access_token(updated)
	rt, _=c.auth_service._create_refresh_token(updated)
	
	return created({"success": True, "message": "Welcome! Your business is ready. Start using AI tools now.",
		"data": {"business_id": resp.business_id, "status": "active", "next_step": "dashboard", "access_token": at,
			"refresh_token": rt, "token_type": "Bearer", }, }, request_id)
