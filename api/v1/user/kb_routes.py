"""
Knowledge Base API Routes
=========================

Endpoints for Knowledge Base entry management.
Mounted as part of the user routes at /v1/businesses/me/knowledge-base/*.

Two access patterns:
  1. User-facing CRUD: /v1/businesses/me/knowledge-base/*
     (authenticated, scoped to current user's business)
  2. Internal resolve: /v1/business/{business_id}/knowledge-base/resolve
     (called by Context Engine, service-to-service)
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status

from api.v1.business_mode.dependencies import BusinessModeScope
from api.v1.business_mode.enums import ActionKey
from api.v1.business_mode.guards import check_entitlement, record_entitled_usage
from api.v1.internal_auth import verify_internal_service_key
from models.kb_requests import (CreateKBEntryRequest, UpdateKBEntryRequest, KBResolveRequest, KBTrackUsageRequest,
								StyleExtractionRequest, )
from services.knowledge_base_service import KnowledgeBaseService
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

logger=StructuredLogger.get_logger("business-service")


def get_kb_service():
	"""Dependency provider for KnowledgeBaseService."""
	from container import get_container
	return get_container().knowledge_base_service


def get_current_user():
	"""Forward import to avoid circular deps."""
	from api.v1.auth.dependencies import get_current_user as _get_current_user
	return _get_current_user


# ═══════════════════════════════════════════════════════════════════════════════
# USER-FACING ROUTES (authenticated, scoped to current user's business)
# ═══════════════════════════════════════════════════════════════════════════════

user_kb_router=APIRouter(prefix="/businesses", tags=["knowledge-base"])


def _business_mode_scope(current_user: dict, business_id: str) -> BusinessModeScope:
	return BusinessModeScope.from_user(current_user, business_id=business_id)


def _kb_entry_is_active(entry: dict | None) -> bool:
	return bool(entry and entry.get("status")=="active" and entry.get("is_active", True) is not False)


@user_kb_router.post("/me/knowledge-base", status_code=status.HTTP_201_CREATED, summary="Create KB entry",
					 description="Create a Knowledge Base entry (template, style guide, instructions, etc.).")
@api_handler()
async def create_kb_entry(request: CreateKBEntryRequest, current_user: dict = Depends(get_current_user()),
						  service: KnowledgeBaseService = Depends(get_kb_service), ):
	"""Create a new Knowledge Base entry for this business."""
	business_id=current_user.get("business_id")
	user_id=current_user.get("sub")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	business_mode_scope=_business_mode_scope(current_user, business_id)
	check_entitlement(action_key=ActionKey.CREATE_KB_ENTRY.value, scope=business_mode_scope)
	
	try:
		result=service.create_entry(business_id=business_id, user_id=user_id, data=request.model_dump(), )

		logger.info("KB entry created via API", user_id=user_id, business_id=business_id,
					entry_id=result.get("entry_id"))
		record_entitled_usage(action_key=ActionKey.CREATE_KB_ENTRY.value, scope=business_mode_scope)
		
		return {"success": True, "message": "Knowledge base entry created!", "data": result}
	
	except ValueError as e:
		raise HTTPException(status_code=400, detail={"code": "KB_ERROR", "message": str(e)})


@user_kb_router.get("/me/knowledge-base", summary="List KB entries",
					description="List Knowledge Base entries with filtering and pagination.")
@api_handler()
async def list_kb_entries(entry_type: Optional[str] = None, scope: Optional[str] = None,
						  is_active: Optional[bool] = None, search: Optional[str] = None, page: int = 1,
						  page_size: int = 20, sort_by: str = "updated_at", sort_order: str = "desc",
						  current_user: dict = Depends(get_current_user()),
						  service: KnowledgeBaseService = Depends(get_kb_service), ):
	"""List KB entries for this business."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	result=service.list_entries(business_id=business_id, entry_type=entry_type, scope=scope, is_active=is_active,
								search=search, page=max(1, page), page_size=min(page_size, 50), sort_by=sort_by,
								sort_order=sort_order, )
	
	return {"success": True, "data": result}


@user_kb_router.get("/me/knowledge-base/stats", summary="Get KB stats",
					description="Get usage statistics for Knowledge Base entries.")
@api_handler()
async def get_kb_stats(current_user: dict = Depends(get_current_user()),
					   service: KnowledgeBaseService = Depends(get_kb_service), ):
	"""Get KB usage statistics."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	stats=service.get_stats(business_id)
	return {"success": True, "data": stats}


@user_kb_router.post("/me/knowledge-base/extract-style", summary="Extract style rules from document",
					 description="Analyze a document and extract reusable style rules as KB entry suggestions.")
@api_handler()
async def extract_style(request: StyleExtractionRequest, current_user: dict = Depends(get_current_user()),
						service: KnowledgeBaseService = Depends(get_kb_service), ):
	"""Extract style rules from a pasted document via Context Engine."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	try:
		result=service.extract_style(document_text=request.document_text, document_title=request.document_title, )
		return {"success": True, "data": result}
	except ValueError as e:
		error_msg=str(e)
		if "timed out" in error_msg or "unavailable" in error_msg or "returned an error" in error_msg:
			raise HTTPException(status_code=502, detail={"code": "STYLE_EXTRACTION_FAILED", "message": error_msg})
		raise HTTPException(status_code=400, detail={"code": "CONTENT_TOO_SHORT", "message": error_msg})


@user_kb_router.get("/me/knowledge-base/{entry_id}", summary="Get KB entry",
					description="Get a specific Knowledge Base entry with full content.")
@api_handler()
async def get_kb_entry(entry_id: str, current_user: dict = Depends(get_current_user()),
					   service: KnowledgeBaseService = Depends(get_kb_service), ):
	"""Get a KB entry with full content."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	entry=service.get_entry(entry_id, business_id)
	
	if not entry:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Knowledge base entry not found"})
	
	return {"success": True, "data": entry}


@user_kb_router.put("/me/knowledge-base/{entry_id}", summary="Update KB entry",
					description="Update a Knowledge Base entry. Only provided fields are updated.")
@api_handler()
async def update_kb_entry(entry_id: str, request: UpdateKBEntryRequest,
						  current_user: dict = Depends(get_current_user()),
						  service: KnowledgeBaseService = Depends(get_kb_service), ):
	"""Update a KB entry."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	update_data=request.model_dump(exclude_none=True)
	
	if not update_data:
		raise HTTPException(status_code=400, detail={"code": "EMPTY_UPDATE", "message": "No fields to update"})
	
	result=service.update_entry(entry_id, business_id, update_data)
	
	if not result:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Knowledge base entry not found"})
	
	logger.info("KB entry updated via API", user_id=current_user.get("sub"), business_id=business_id, entry_id=entry_id)
	
	return {"success": True, "message": "Entry updated!", "data": result}


@user_kb_router.delete("/me/knowledge-base/{entry_id}", summary="Delete KB entry",
					   description="Delete a Knowledge Base entry.")
@api_handler()
async def delete_kb_entry(entry_id: str, current_user: dict = Depends(get_current_user()),
						  service: KnowledgeBaseService = Depends(get_kb_service), ):
	"""Delete a KB entry."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	deleted=service.delete_entry(entry_id, business_id)
	
	if not deleted:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Knowledge base entry not found"})
	
	logger.info("KB entry deleted via API", user_id=current_user.get("sub"), business_id=business_id, entry_id=entry_id)
	
	return {"success": True, "message": "Entry deleted"}


@user_kb_router.post("/me/knowledge-base/{entry_id}/toggle", summary="Toggle KB entry",
					 description="Enable or disable a Knowledge Base entry.")
@api_handler()
async def toggle_kb_entry(entry_id: str, current_user: dict = Depends(get_current_user()),
						  service: KnowledgeBaseService = Depends(get_kb_service), ):
	"""Toggle a KB entry's active state."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	existing=service.get_entry(entry_id, business_id)
	if not existing:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Knowledge base entry not found"})
	if not _kb_entry_is_active(existing):
		business_mode_scope=_business_mode_scope(current_user, business_id)
		check_entitlement(action_key=ActionKey.CREATE_KB_ENTRY.value, scope=business_mode_scope)

	result=service.toggle_entry(entry_id, business_id)

	if not result:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Knowledge base entry not found"})
	
	status_msg="enabled" if result.get("is_active") else "disabled"
	return {"success": True, "message": f"Entry {status_msg}!", "data": result}


# ═══════════════════════════════════════════════════════════════════════════════
# INTERNAL RESOLVE ROUTE (service-to-service, called by Context Engine)
# ═══════════════════════════════════════════════════════════════════════════════

internal_kb_router=APIRouter(prefix="/business", tags=["knowledge-base-internal"],
							 dependencies=[Depends(verify_internal_service_key)])


@internal_kb_router.post("/{business_id}/knowledge-base/resolve", summary="Resolve KB entries for context",
						 description="Internal endpoint called by Context Engine to resolve applicable KB entries.")
@api_handler()
async def resolve_kb_entries(business_id: str, request: KBResolveRequest,
							 service: KnowledgeBaseService = Depends(get_kb_service), ):
	"""
	Resolve applicable KB entries for a given context.

	Called by Context Engine during pre-LLM phase. Returns entries
	within the specified token budget, ready for prompt injection.
	"""
	result=service.resolve_for_context(business_id=business_id, domain=request.domain, subdomain=request.subdomain,
									   project_id=request.project_id, document_id=request.document_id,
									   active_tools=request.active_tools, token_budget=request.token_budget,
									   entry_ids=request.entry_ids, auto_apply_only=request.auto_apply_only,
									   entry_types=request.entry_types, max_entries=request.max_entries, )
	
	return {"success": True, "data": result}


@internal_kb_router.post("/{business_id}/knowledge-base/track-usage", summary="Track KB entry usage",
						 description="Internal endpoint called by Context Engine after LLM generation.")
@api_handler()
async def track_kb_entry_usage(business_id: str, request: KBTrackUsageRequest,
							   service: KnowledgeBaseService = Depends(get_kb_service), ):
	service.track_usage(request.entry_ids)
	return {"success": True}
