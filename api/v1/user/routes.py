"""
User Business API Routes.

Endpoints for business owners to manage their own business:
- Register their business
- View/update their business
- View analytics

Uses shared_layer for logging and exception handling.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.dependencies import (get_registration_service, get_profile_service, get_tool_service, get_tool_request_service,
							  get_document_service, get_project_service, get_custom_tool_service,
							  get_tool_catalog_service, )
from api.v1.auth.dependencies import get_current_user, get_auth_container
from api.v1.business_mode.config import mcp_tier_for_plan
from api.v1.business_mode.dependencies import BusinessModeScope, get_business_mode_bundle
from api.v1.business_mode.enums import ActionKey
from api.v1.business_mode.guards import check_entitlement, record_entitled_usage
from config.settings import get_settings
from exceptions import BusinessNotFoundException, BusinessAlreadyExistsException
from models.custom_tools import CreateCustomToolDraftRequest, UpdateCustomToolDraftRequest
from models.requests import (RegisterBusinessRequest, UpdateBusinessRequest, ToolConfigRequest, CreateCustomToolRequest,
							 UpdateCustomToolRequest, )
from services.custom_tool_service import CustomToolService, CustomToolValidationFailed
from services.domain_catalog_service import get_domain_catalog
from services.profile_service import ProfileService
from services.registration_service import RegistrationService
from services.tool_catalog_service import ToolCatalogService
from services.tool_request_service import (ToolRequestService, CreateToolRequestInput, ToolRequestListResponse)
from services.tool_service import ToolService
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

logger=StructuredLogger.get_logger("business-service")

router=APIRouter(prefix="/businesses", tags=["user-business"])


def _ensure_custom_tool_authoring_enabled(operation: str, current_user: dict) -> None:
	"""Reject beta custom-tool mutations unless the deployment explicitly enables them."""
	if get_settings().is_custom_tool_authoring_enabled:
		return

	logger.info("Custom tool mutation rejected because authoring is disabled", component="UserRoutes",
				operation=operation, user_id=current_user.get("sub"), business_id=current_user.get("business_id"))
	raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"code": "CUSTOM_TOOL_AUTHORING_DISABLED",
																	   "message": "Custom tool authoring is paused for beta while the tool boundary is hardened."})


# ═══════════════════════════════════════════════════════════════════════════════
# BUSINESS REGISTRATION (for authenticated users)
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/domain-catalog", summary="Get domain catalog",
			description="Return vertical/domain choices for business registration. Requires auth but no registered business.", )
@api_handler()
async def get_business_domain_catalog(current_user: dict = Depends(get_current_user)):
	"""Return available domains/subdomains for business registration."""
	return {"success": True, "data": get_domain_catalog()}


@router.post("/register", status_code=status.HTTP_201_CREATED, summary="Register business",
			 description="Register a new business for the authenticated user. Business is immediately active.", )
@api_handler()
async def register_business(request: RegisterBusinessRequest, current_user: dict = Depends(get_current_user),
							service: RegistrationService = Depends(get_registration_service), ):
	"""
	Register a new business for the current user.

	SIMPLIFIED FLOW (Jan 2026):
	- Business is set to ACTIVE immediately after registration
	- No enrichment/crawling step - users get immediate access to tools
	- Website URL is optional and stored for future reference only
	"""
	logger.info("Registration request received", component="UserRoutes", operation="register_business",
				user_id=current_user.get("sub"), has_business_id=bool(current_user.get("business_id")),
				domain=request.domain, subdomain=request.subdomain)

	# Check if user already has a business
	if current_user.get("business_id"):
		logger.warning("User already has a business", component="UserRoutes", operation="register_business_rejected",
					   user_id=current_user.get("sub"), existing_business_id=current_user.get("business_id"))
		raise HTTPException(status_code=400,
							detail={"code": "BUSINESS_EXISTS", "message": "You already have a registered business"})

	try:
		response=await service.register(request)

		# Link business to user
		container=get_auth_container()
		container.user_repo.link_business(current_user["sub"], response.business_id)
		
		# Get updated user and generate new tokens with business_id
		updated_user=container.user_repo.get_by_id(current_user["sub"])
		
		# Create default "General" project for the new business
		from api.dependencies import get_project_service
		project_svc=get_project_service()
		project_svc.create_default_project(response.business_id)
		
		logger.info("User registered business - set to ACTIVE immediately", component="UserRoutes",
					operation="register_business_complete", user_id=current_user["sub"],
					business_id=response.business_id, )
		
		# Generate new tokens with business_id included
		access_token=container.auth_service._create_access_token(updated_user)
		refresh_token, _=container.auth_service._create_refresh_token(updated_user)
		
		return {"success": True, "message": "Welcome! Your business is ready. Start using AI tools now.",
				"data": {"business_id": response.business_id, "status": "active",  # Always active in simplified flow
						 "next_step": "dashboard",  # Go straight to dashboard
						 # Include new tokens with business_id
						 "access_token": access_token, "refresh_token": refresh_token, "token_type": "Bearer", }}
	
	except ValueError as e:
		logger.error("Registration failed - business already exists", component="UserRoutes",
					 operation="register_business_failed", user_id=current_user.get("sub"), error_message=str(e)[:200])
		raise BusinessAlreadyExistsException(identifier=request.phone,
											 existing_business_name=str(e).split(": ")[-1] if ": " in str(
												 e) else "Unknown", )


# ═══════════════════════════════════════════════════════════════════════════════
# MY BUSINESS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/me", summary="Get my business", description="Get the current user's business profile.", )
@api_handler()
async def get_my_business(current_user: dict = Depends(get_current_user),
						  service: ProfileService = Depends(get_profile_service), ):
	"""Get current user's business."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You haven't registered a business yet"})
	
	profile=service.get_profile(business_id)
	
	if not profile:
		raise HTTPException(status_code=404, detail={"code": "NO_BUSINESS", "message": "Business not found"})
	
	return {"success": True, "data": profile.model_dump() if hasattr(profile, 'model_dump') else profile}


@router.put("/me", summary="Update my business", description="Update the current user's business profile.", )
@api_handler()
async def update_my_business(request: UpdateBusinessRequest, current_user: dict = Depends(get_current_user),
							 service: ProfileService = Depends(get_profile_service), ):
	"""Update current user's business."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You haven't registered a business yet"})
	
	profile=service.update_profile(business_id, request)
	
	if not profile:
		raise BusinessNotFoundException(business_id)
	
	logger.info("User updated business", user_id=current_user["sub"], business_id=business_id, )
	
	return {"success": True, "data": profile.model_dump() if hasattr(profile, 'model_dump') else profile}


# ═══════════════════════════════════════════════════════════════════════════════
# TOOLS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/me/tools", summary="Get my tools", description="Get tool configuration for current user's business.", )
@api_handler()
async def get_my_tools(current_user: dict = Depends(get_current_user),
					   service: ToolService = Depends(get_tool_service), ):
	"""Get tools for current user's business."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You haven't registered a business yet"})
	
	tools=service.get_tools(business_id)
	
	if not tools:
		raise BusinessNotFoundException(business_id)
	
	return {"success": True, "data": tools.model_dump() if hasattr(tools, 'model_dump') else tools}


@router.post("/me/tools", summary="Update my tools",
			 description="Update tool configuration for current user's business.", )
@api_handler()
async def update_my_tools(request: ToolConfigRequest, current_user: dict = Depends(get_current_user),
						  service: ToolService = Depends(get_tool_service), ):
	"""Update tools for current user's business."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You haven't registered a business yet"})
	
	tools=service.update_tools(business_id, request)
	
	if not tools:
		raise BusinessNotFoundException(business_id)
	
	logger.info("User updated tools", user_id=current_user["sub"], business_id=business_id, )
	
	return {"success": True, "data": tools.model_dump() if hasattr(tools, 'model_dump') else tools}


# ═══════════════════════════════════════════════════════════════════════════════
# ANALYTICS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/me/analytics", summary="Get my analytics", description="Get analytics for current user's business.", )
@api_handler()
async def get_my_analytics(start_date: Optional[str] = None, end_date: Optional[str] = None,
						   current_user: dict = Depends(get_current_user), ):
	"""Get analytics for current user's business."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You haven't registered a business yet"})
	
	# TODO: Implement analytics service
	# For now, return placeholder data
	return {"success": True,
			"data": {"period": {"start_date": start_date or "2025-01-01", "end_date": end_date or "2025-01-30"},
					 "summary": {"total_conversations": 0, "total_messages": 0, "unique_customers": 0,
								 "avg_response_time_ms": 0, "satisfaction_score": 0}, "daily_stats": [],
					 "top_questions": [], "channel_breakdown": {"web": 0}}}


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL CATEGORIES
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/tool-categories", summary="Get valid tool categories",
			description="Returns the list of valid tool categories for the category dropdown.")
@api_handler()
async def get_tool_categories(current_user: dict = Depends(get_current_user)):
	"""Return valid tool categories."""
	return {"success": True, "data": ["search", "analysis", "generation", "lookup", "info"]}


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL REQUESTS
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/me/tool-requests", response_model=dict, status_code=status.HTTP_201_CREATED,
			 summary="Submit tool request",
			 description="Submit a request for a new tool. This helps us understand what tools you need.", )
@api_handler()
async def create_tool_request(request: CreateToolRequestInput, current_user: dict = Depends(get_current_user),
							  service: ToolRequestService = Depends(get_tool_request_service), ):
	"""
	Submit a tool request.
	
	This is part of our feedback flywheel - tell us what tools you need,
	and we'll build them based on demand across all businesses.
	"""
	business_id=current_user.get("business_id")
	user_id=current_user.get("sub")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	try:
		result=service.create_request(user_id=user_id, business_id=business_id, input_data=request)
		
		logger.info("Tool request submitted", user_id=user_id, business_id=business_id, request_id=result.request_id)
		
		return {"success": True, "message": "Tool request submitted successfully. We'll review it soon!",
				"data": result.model_dump()}
	
	except ValueError as e:
		raise HTTPException(status_code=400, detail={"code": "INVALID_REQUEST", "message": str(e)})


@router.get("/me/tool-requests", response_model=ToolRequestListResponse, summary="List my tool requests",
			description="Get all tool requests submitted by your business.", )
@api_handler()
async def list_my_tool_requests(status_filter: Optional[str] = None, page: int = 1, page_size: int = 20,
								current_user: dict = Depends(get_current_user),
								service: ToolRequestService = Depends(get_tool_request_service), ):
	"""List tool requests for current user's business."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	return service.list_my_requests(business_id=business_id, status=status_filter, page=page,
									page_size=min(page_size, 50)  # Cap at 50
									)


@router.get("/me/tool-requests/{request_id}", summary="Get tool request",
			description="Get details of a specific tool request.", )
@api_handler()
async def get_tool_request(request_id: str, current_user: dict = Depends(get_current_user),
						   service: ToolRequestService = Depends(get_tool_request_service), ):
	"""Get a specific tool request."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	result=service.get_request(request_id, business_id)
	
	if not result:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Tool request not found"})
	
	return {"success": True, "data": result.model_dump()}


@router.delete("/me/tool-requests/{request_id}", summary="Delete tool request",
			   description="Delete a pending tool request (only your own).", )
@api_handler()
async def delete_tool_request(request_id: str, current_user: dict = Depends(get_current_user),
							  service: ToolRequestService = Depends(get_tool_request_service), ):
	"""Delete a tool request (only pending, only own)."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	try:
		deleted=service.delete_request(request_id, business_id)
		
		if not deleted:
			raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Tool request not found"})
		
		return {"success": True, "message": "Tool request deleted"}
	
	except ValueError as e:
		raise HTTPException(status_code=400, detail={"code": "INVALID_OPERATION", "message": str(e)})


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL REQUEST DISCOVERY (See what others requested, upvote)
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/tool-requests/discover", response_model=ToolRequestListResponse, summary="Discover tool requests",
			description="See tool requests from other businesses. Upvote ones you want too!", )
@api_handler()
async def discover_tool_requests(page: int = 1, page_size: int = 20, current_user: dict = Depends(get_current_user),
								 service: ToolRequestService = Depends(get_tool_request_service), ):
	"""
	Discover tool requests from other businesses.
	
	Shows pending requests sorted by upvotes.
	Upvote requests you want to help prioritize them!
	"""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	return service.list_all_requests(current_business_id=business_id, page=page, page_size=min(page_size, 50))


@router.post("/tool-requests/{request_id}/upvote", summary="Upvote tool request",
			 description="Upvote a tool request to help prioritize it.", )
@api_handler()
async def upvote_tool_request(request_id: str, current_user: dict = Depends(get_current_user),
							  service: ToolRequestService = Depends(get_tool_request_service), ):
	"""Upvote a tool request."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	try:
		result=service.upvote_request(request_id, business_id)
		
		if not result:
			raise HTTPException(status_code=400,
								detail={"code": "ALREADY_UPVOTED", "message": "You've already upvoted this request"})
		
		return {"success": True, "message": "Upvote added!", "data": result.model_dump()}
	
	except ValueError as e:
		raise HTTPException(status_code=400, detail={"code": "INVALID_OPERATION", "message": str(e)})


@router.delete("/tool-requests/{request_id}/upvote", summary="Remove upvote",
			   description="Remove your upvote from a tool request.", )
@api_handler()
async def remove_upvote(request_id: str, current_user: dict = Depends(get_current_user),
						service: ToolRequestService = Depends(get_tool_request_service), ):
	"""Remove upvote from a tool request."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	result=service.remove_upvote(request_id, business_id)
	
	if not result:
		raise HTTPException(status_code=400,
							detail={"code": "NOT_UPVOTED", "message": "You haven't upvoted this request"})
	
	return {"success": True, "message": "Upvote removed", "data": result.model_dump()}


# ═══════════════════════════════════════════════════════════════════════════════
# CUSTOM TOOL DRAFTS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/me/custom-tool-drafts", summary="List custom tool drafts",
			description="List editable custom tool drafts for the current business.", )
@api_handler()
async def list_custom_tool_drafts(current_user: dict = Depends(get_current_user),
								  service: CustomToolService = Depends(get_custom_tool_service), ):
	"""List custom tool drafts for this business."""
	business_id=current_user.get("business_id")

	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})

	drafts=service.list_drafts(business_id)
	return {"success": True, "data": drafts, "total": len(drafts)}


@router.post("/me/custom-tool-drafts", status_code=status.HTTP_201_CREATED, summary="Create custom tool draft",
			 description="Create an editable custom tool draft. Drafts do not enter the MCP catalog until published.", )
@api_handler()
async def create_custom_tool_draft(request: CreateCustomToolDraftRequest,
								   current_user: dict = Depends(get_current_user),
								   service: CustomToolService = Depends(get_custom_tool_service), ):
	"""Create a custom tool draft."""
	business_id=current_user.get("business_id")
	user_id=current_user.get("sub")

	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})

	_ensure_custom_tool_authoring_enabled("create_custom_tool_draft", current_user)
	result=service.create_draft(
		business_id=business_id,
		user_id=user_id,
		payload=request.payload.model_dump(exclude_none=True),
		source_tool_id=request.source_tool_id,
	)
	return {"success": True, "message": "Draft saved", "data": result}


@router.get("/me/custom-tool-drafts/{draft_id}", summary="Get custom tool draft",
			description="Get a specific custom tool draft.", )
@api_handler()
async def get_custom_tool_draft(draft_id: str, current_user: dict = Depends(get_current_user),
								service: CustomToolService = Depends(get_custom_tool_service), ):
	"""Get a custom tool draft."""
	business_id=current_user.get("business_id")
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	draft=service.get_draft(draft_id, business_id)
	if not draft:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Custom tool draft not found"})
	return {"success": True, "data": draft}


@router.put("/me/custom-tool-drafts/{draft_id}", summary="Update custom tool draft",
			description="Update a custom tool draft and return validation status.", )
@api_handler()
async def update_custom_tool_draft(draft_id: str, request: UpdateCustomToolDraftRequest,
								   current_user: dict = Depends(get_current_user),
								   service: CustomToolService = Depends(get_custom_tool_service), ):
	"""Update a custom tool draft."""
	business_id=current_user.get("business_id")
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	_ensure_custom_tool_authoring_enabled("update_custom_tool_draft", current_user)
	draft=service.update_draft(draft_id, business_id, request.payload.model_dump(exclude_none=True))
	if not draft:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Custom tool draft not found"})
	return {"success": True, "message": "Draft saved", "data": draft}


@router.post("/me/custom-tool-drafts/{draft_id}/validate", summary="Validate custom tool draft",
			 description="Run the custom tool quality gate without publishing.", )
@api_handler()
async def validate_custom_tool_draft(draft_id: str, current_user: dict = Depends(get_current_user),
									 service: CustomToolService = Depends(get_custom_tool_service), ):
	"""Validate a custom tool draft."""
	business_id=current_user.get("business_id")
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	validation=service.validate_draft(draft_id, business_id)
	if validation is None:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Custom tool draft not found"})
	return {"success": True, "data": validation}


@router.post("/me/custom-tool-drafts/{draft_id}/publish", status_code=status.HTTP_201_CREATED,
			 summary="Publish custom tool draft",
			 description="Validate, compile, and publish a custom tool draft into the MCP catalog.", )
@api_handler()
async def publish_custom_tool_draft(draft_id: str, current_user: dict = Depends(get_current_user),
									profile_service: ProfileService = Depends(get_profile_service),
									service: CustomToolService = Depends(get_custom_tool_service), ):
	"""Publish a custom tool draft."""
	business_id=current_user.get("business_id")
	user_id=current_user.get("sub")
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	_ensure_custom_tool_authoring_enabled("publish_custom_tool_draft", current_user)
	business_mode_scope=BusinessModeScope.from_user(current_user, business_id=business_id)
	check_entitlement(action_key=ActionKey.PUBLISH_CUSTOM_TOOL.value, scope=business_mode_scope)
	business=profile_service.get_profile(business_id)
	vertical=getattr(business, 'domain', 'all') if business else 'all'
	plan_code, _, _, _=get_business_mode_bundle().entitlement_service.resolve_effective_plan(
		business_id,
		user_id=business_mode_scope.user_id,
		legacy_plan=getattr(business, 'plan', None) if business else None,
	)
	business_plan=plan_code.value
	try:
		result=service.publish_draft(draft_id, business_id, user_id, vertical, business_plan)
	except CustomToolValidationFailed as e:
		raise HTTPException(status_code=400, detail={"code": "CUSTOM_TOOL_VALIDATION_FAILED",
													 "message": str(e), "validation": e.validation.model_dump()})
	except ValueError as e:
		raise HTTPException(status_code=400, detail={"code": "INVALID_CUSTOM_TOOL_DRAFT", "message": str(e)})
	get_business_mode_bundle().resource_counter_service.record_delta(
		business_id=business_id,
		resource="custom_tools",
		delta=1,
		source="custom_tool_draft_publish",
		idempotency_key=f"custom_tool_draft_publish:{business_id}:{draft_id}",
		metadata={"draft_id": draft_id, "tool_id": result.get("tool_id")},
	)
	record_entitled_usage(action_key=ActionKey.PUBLISH_CUSTOM_TOOL.value, scope=business_mode_scope)
	return {"success": True, "message": "Tool published successfully!", "data": result}


@router.delete("/me/custom-tool-drafts/{draft_id}", summary="Delete custom tool draft",
			   description="Delete an unpublished custom tool draft.", )
@api_handler()
async def delete_custom_tool_draft(draft_id: str, current_user: dict = Depends(get_current_user),
								   service: CustomToolService = Depends(get_custom_tool_service), ):
	"""Delete a custom tool draft."""
	business_id=current_user.get("business_id")
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	_ensure_custom_tool_authoring_enabled("delete_custom_tool_draft", current_user)
	deleted=service.delete_draft(draft_id, business_id)
	if not deleted:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Custom tool draft not found"})
	return {"success": True, "message": "Draft deleted"}


# ═══════════════════════════════════════════════════════════════════════════════
# CUSTOM TOOLS (Published tool list/get/update/delete/toggle)
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/me/custom-tools", status_code=status.HTTP_201_CREATED, summary="Create custom tool",
			 description="Create a custom AI tool for your business. Uses the same schema as system tools.", )
@api_handler()
async def create_custom_tool(request: CreateCustomToolRequest, current_user: dict = Depends(get_current_user),
							 profile_service: ProfileService = Depends(get_profile_service),
							 service: CustomToolService = Depends(get_custom_tool_service), ):
	"""Create a custom AI tool."""
	business_id=current_user.get("business_id")
	user_id=current_user.get("sub")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	_ensure_custom_tool_authoring_enabled("create_custom_tool", current_user)
	business_mode_scope=BusinessModeScope.from_user(current_user, business_id=business_id)
	check_entitlement(action_key=ActionKey.PUBLISH_CUSTOM_TOOL.value, scope=business_mode_scope)
	
	# Get business domain for vertical scoping
	business=profile_service.get_profile(business_id)
	vertical=getattr(business, 'domain', 'all') if business else 'all'
	plan_code, _, _, _=get_business_mode_bundle().entitlement_service.resolve_effective_plan(
		business_id,
		user_id=business_mode_scope.user_id,
		legacy_plan=getattr(business, 'plan', None) if business else None,
	)
	business_plan=plan_code.value
	
	try:
		result=service.create_tool(
			business_id=business_id,
			user_id=user_id,
			vertical=vertical,
			data=request.model_dump(),
			business_plan=business_plan,
		)
	except CustomToolValidationFailed as e:
		raise HTTPException(status_code=400, detail={"code": "CUSTOM_TOOL_VALIDATION_FAILED",
													 "message": str(e), "validation": e.validation.model_dump()})
	
	logger.info("Custom tool created", user_id=user_id, business_id=business_id, tool_id=result.get("tool_id"))
	get_business_mode_bundle().resource_counter_service.record_delta(
		business_id=business_id,
		resource="custom_tools",
		delta=1,
		source="custom_tool_create",
		idempotency_key=f"custom_tool_create:{business_id}:{result.get('tool_id')}",
		metadata={"tool_id": result.get("tool_id")},
	)
	record_entitled_usage(action_key=ActionKey.PUBLISH_CUSTOM_TOOL.value, scope=business_mode_scope)
	
	return {"success": True, "message": "Tool created successfully!", "data": result}


@router.get("/me/custom-tools", summary="List my custom tools",
			description="Get all custom tools created by your business.", )
@api_handler()
async def list_custom_tools(current_user: dict = Depends(get_current_user),
							profile_service: ProfileService = Depends(get_profile_service),
							service: CustomToolService = Depends(get_custom_tool_service), ):
	"""List all custom tools for this business."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	tools=service.list_tools(business_id)
	business=profile_service.get_profile(business_id)
	business_mode_scope=BusinessModeScope.from_user(current_user, business_id=business_id)
	plan_code, _, _, _=get_business_mode_bundle().entitlement_service.resolve_effective_plan(
		business_id,
		user_id=business_mode_scope.user_id,
		legacy_plan=getattr(business, 'plan', None) if business else None,
	)
	business_plan=plan_code.value
	limit_value=get_business_mode_bundle().plan_service.get_limit(business_plan, "custom_tools")
	limit=None if limit_value == -1 else int(limit_value or 0)
	total=len(tools)
	return {
		"success": True,
		"data": tools,
		"total": total,
		"limit": limit,
		"remaining": None if limit is None else max(limit - total, 0),
		"authoring_enabled": get_settings().is_custom_tool_authoring_enabled,
		"business_tier": mcp_tier_for_plan(business_plan),
	}


@router.get("/me/custom-tools/{tool_id}", summary="Get custom tool",
			description="Get details of a specific custom tool.", )
@api_handler()
async def get_custom_tool(tool_id: str, current_user: dict = Depends(get_current_user),
						  service: CustomToolService = Depends(get_custom_tool_service), ):
	"""Get a specific custom tool."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	tool=service.get_tool(tool_id, business_id)
	
	if not tool:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Custom tool not found"})
	
	return {"success": True, "data": tool}


@router.put("/me/custom-tools/{tool_id}", summary="Update custom tool",
			description="Update a custom AI tool. Only provided fields are updated.", )
@api_handler()
async def update_custom_tool(tool_id: str, request: UpdateCustomToolRequest,
							 current_user: dict = Depends(get_current_user),
							 service: CustomToolService = Depends(get_custom_tool_service), ):
	"""Update a custom tool."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	_ensure_custom_tool_authoring_enabled("update_custom_tool", current_user)
	
	# Only send non-None fields
	update_data=request.model_dump(exclude_none=True)
	
	if not update_data:
		raise HTTPException(status_code=400, detail={"code": "EMPTY_UPDATE", "message": "No fields to update"})
	
	try:
		result=service.update_tool(tool_id, business_id, update_data)
	except CustomToolValidationFailed as e:
		raise HTTPException(status_code=400, detail={"code": "CUSTOM_TOOL_VALIDATION_FAILED",
													 "message": str(e), "validation": e.validation.model_dump()})
	
	if not result:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND",
													 "message": "Custom tool not found or not owned by your business"})
	
	logger.info("Custom tool updated", user_id=current_user.get("sub"), business_id=business_id, tool_id=tool_id)
	
	return {"success": True, "message": "Tool updated successfully!", "data": result}


@router.delete("/me/custom-tools/{tool_id}", summary="Delete custom tool",
			   description="Delete a custom AI tool (only your own business tools).", )
@api_handler()
async def delete_custom_tool(tool_id: str, current_user: dict = Depends(get_current_user),
							 service: CustomToolService = Depends(get_custom_tool_service), ):
	"""Delete a custom tool."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	_ensure_custom_tool_authoring_enabled("delete_custom_tool", current_user)
	
	deleted=service.delete_tool(tool_id, business_id)
	
	if not deleted:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND",
													 "message": "Custom tool not found or not owned by your business"})
	
	logger.info("Custom tool deleted", user_id=current_user.get("sub"), business_id=business_id, tool_id=tool_id)
	get_business_mode_bundle().resource_counter_service.record_delta(
		business_id=business_id,
		resource="custom_tools",
		delta=-1,
		source="custom_tool_delete",
		idempotency_key=f"custom_tool_delete:{business_id}:{tool_id}",
		metadata={"tool_id": tool_id},
	)
	
	return {"success": True, "message": "Tool deleted"}


@router.post("/me/custom-tools/{tool_id}/toggle", summary="Toggle custom tool",
			 description="Enable or disable a custom tool. Only enabled tools appear in Ask AI.", )
@api_handler()
async def toggle_custom_tool(tool_id: str, current_user: dict = Depends(get_current_user),
							 service: CustomToolService = Depends(get_custom_tool_service), ):
	"""Toggle a custom tool's enabled state."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	_ensure_custom_tool_authoring_enabled("toggle_custom_tool", current_user)
	
	current_tool=service.get_tool(tool_id, business_id)
	if not current_tool:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Tool not found"})
	allow_plan_disabled_enable=False
	if not current_tool.get("enabled") and current_tool.get("disabled_by_plan"):
		snapshot=get_business_mode_bundle().entitlement_service.get_snapshot(
			business_id=business_id,
			user_id=current_user.get("sub"),
		)
		custom_tools=snapshot.usage.get("custom_tools")
		if custom_tools and (custom_tools.limit == -1 or custom_tools.used < custom_tools.limit):
			allow_plan_disabled_enable=True
		else:
			raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
								detail={"code": "CUSTOM_TOOL_PLAN_DISABLED",
										"message": "This custom tool is disabled by your current plan. Delete other custom tools or upgrade to enable it."})

	try:
		result=service.toggle_tool(tool_id, business_id, allow_plan_disabled_enable=allow_plan_disabled_enable)
	except PermissionError as e:
		raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
							detail={"code": "CUSTOM_TOOL_PLAN_DISABLED", "message": str(e)})
	except CustomToolValidationFailed as e:
		raise HTTPException(status_code=400, detail={"code": "CUSTOM_TOOL_VALIDATION_FAILED",
													 "message": str(e), "validation": e.validation.model_dump()})
	
	if not result:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Tool not found"})
	
	status_msg="enabled" if result.get("enabled") else "disabled"
	
	return {"success": True, "message": f"Tool {status_msg}!", "data": result}


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL CATALOG (Read from MongoDB - Tools as Data)
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/me/tool-catalog", summary="Get tool catalog",
			description="Get all available tools for your business based on domain and subscription tier.", )
@api_handler()
async def get_tool_catalog(category: Optional[str] = None, current_user: dict = Depends(get_current_user),
						   profile_service: ProfileService = Depends(get_profile_service),
						   tool_catalog_service: ToolCatalogService = Depends(get_tool_catalog_service), ):
	"""
	Get tool catalog for current business.
	
	Returns all tools with availability based on:
	- Business domain (legal, ca, consulting)
	- Subscription tier (free, pro, enterprise)
	
	Tools are loaded from MongoDB (Tools as Data pattern).
	"""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	# Get business to determine domain and tier
	business=profile_service.get_profile(business_id)
	if not business:
		raise HTTPException(status_code=404, detail={"code": "BUSINESS_NOT_FOUND", "message": "Business not found"})
	
	# Get tier from business plan
	business_mode_scope=BusinessModeScope.from_user(current_user, business_id=business_id)
	plan_code, _, _, _=get_business_mode_bundle().entitlement_service.resolve_effective_plan(
		business_id,
		user_id=business_mode_scope.user_id,
		legacy_plan=getattr(business, 'plan', None),
	)
	user_tier=mcp_tier_for_plan(plan_code)
	
	# Get domain from business
	business_domain=getattr(business, 'domain', 'all')
	data=tool_catalog_service.get_business_catalog(
		business_id=business_id,
		user_tier=user_tier,
		business_domain=business_domain,
		category=category,
	)
	return {"success": True, **data}


@router.get("/me/tool-catalog/{tool_slug}", summary="Get tool details",
			description="Get detailed information about a specific tool.", )
@api_handler()
async def get_tool_details(tool_slug: str, current_user: dict = Depends(get_current_user),
						   profile_service: ProfileService = Depends(get_profile_service),
						   tool_catalog_service: ToolCatalogService = Depends(get_tool_catalog_service), ):
	"""Get detailed tool information including input/output schema."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	# Get business tier
	business=profile_service.get_profile(business_id)
	business_mode_scope=BusinessModeScope.from_user(current_user, business_id=business_id)
	plan_code, _, _, _=get_business_mode_bundle().entitlement_service.resolve_effective_plan(
		business_id,
		user_id=business_mode_scope.user_id,
		legacy_plan=getattr(business, 'plan', None) if business else None,
	)
	user_tier=mcp_tier_for_plan(plan_code)
	business_domain=getattr(business, 'domain', 'all') if business else 'all'
	tool=tool_catalog_service.get_business_tool(
		tool_slug=tool_slug,
		business_id=business_id,
		user_tier=user_tier,
		business_domain=business_domain,
	)
	
	if not tool:
		raise HTTPException(status_code=404,
							detail={"code": "TOOL_NOT_FOUND", "message": f"Tool '{tool_slug}' not found"})
	
	return {"success": True, "tool": tool}


# ═══════════════════════════════════════════════════════════════════════════════
# DOCUMENTS (Upload, List, Delete)
# ═══════════════════════════════════════════════════════════════════════════════

from fastapi import File, UploadFile, Form
from services.document_service import DocumentDeletionCleanupError, DocumentService
from services.project_service import ProjectService
from services.document_processing_trigger import trigger_document_processing


@router.post("/me/documents", status_code=status.HTTP_201_CREATED, summary="Upload document",
			 description="Upload a document for RAG processing. Supported: PDF, DOCX, TXT.", )
@api_handler()
async def upload_document(file: UploadFile = File(...), project_id: Optional[str] = Form(None),
						  current_user: dict = Depends(get_current_user),
						  service: DocumentService = Depends(get_document_service),
						  project_service: ProjectService = Depends(get_project_service), ):
	"""
	Upload a document for the current business.
	
	Documents are stored in S3 (or local storage in dev) and metadata
	is saved to MongoDB. Documents will be processed for RAG.
	If no project_id is provided, the document is assigned to the default "General" project.
	"""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	# If no project specified, assign to the default "General" project
	if not project_id:
		default_id=project_service.get_default_project_id(business_id)
		if not default_id:
			# Safety net: create default project if it doesn't exist (legacy businesses)
			default_project=project_service.create_default_project(business_id)
			default_id=default_project["project_id"]
		project_id=default_id
	
	# Validate file type
	# Secure prod parser alignment: legacy binary .doc is intentionally rejected
	# until a capable parser provider is wired. BasicTextParser only supports
	# .docx, so accepting .doc would create a false "uploaded" contract.
	allowed_types=["application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
				   "text/plain"]
	allowed_extensions=[".pdf", ".docx", ".txt"]
	
	filename=file.filename or "document"
	file_ext="." + filename.split(".")[-1].lower() if "." in filename else ""
	
	if file.content_type not in allowed_types and file_ext not in allowed_extensions:
		raise HTTPException(status_code=400, detail={"code": "INVALID_FILE_TYPE",
													 "message": "Only PDF, DOCX, and TXT files are supported"})
	
	# Read file content
	content=await file.read()

	if len(content) == 0 or (file_ext == ".txt" and not content.strip()):
		raise HTTPException(status_code=400,
							detail={"code": "EMPTY_FILE", "message": "Uploaded file is empty"})
	
	# Validate file size using Business Service config.
	max_size_mb=get_settings().max_file_size_mb
	max_size=max_size_mb * 1024 * 1024
	if len(content) > max_size:
		raise HTTPException(status_code=400,
							detail={"code": "FILE_TOO_LARGE", "message": f"File size exceeds {max_size_mb}MB limit"})
	business_mode_scope=BusinessModeScope.from_user(current_user, business_id=business_id)
	check_entitlement(
		action_key=ActionKey.UPLOAD_DOCUMENT.value,
		scope=business_mode_scope,
		metadata={"upload_size_bytes": len(content)},
	)
	
	try:
		result=service.upload_document(business_id=business_id, filename=filename, content=content,
									   mime_type=file.content_type or "application/octet-stream", project_id=project_id)
	except Exception as e:
		logger.error("Document storage/metadata creation failed", user_id=current_user.get("sub"),
					 business_id=business_id, filename=filename, error=str(e))
		raise HTTPException(status_code=500, detail={"code": "UPLOAD_FAILED", "message": "Failed to upload document"})

	logger.info("Document uploaded", user_id=current_user.get("sub"), business_id=business_id,
				document_id=result["document_id"], filename=filename)

	# Trigger document processing (local: direct call, prod: SQS)
	try:
		trigger_document_processing(
			{"document_id": result["document_id"], "user_id": current_user.get("sub"), "business_id": business_id,
			 "filename": filename, "mime_type": file.content_type or "application/octet-stream",
			 "storage_key": f"documents/{business_id}/{result['document_id']}.{filename.rsplit('.', 1)[-1] if '.' in filename else 'bin'}",
			 "file_size": len(content), "vertical": current_user.get("vertical", "all"), })
	except Exception as e:
		logger.error("Document processing trigger failed", user_id=current_user.get("sub"), business_id=business_id,
					 document_id=result["document_id"], filename=filename, error=str(e))
		try:
			service.delete_document(result["document_id"], business_id)
		except Exception as cleanup_error:
			logger.error("Document cleanup after trigger failure failed", user_id=current_user.get("sub"),
						 business_id=business_id, document_id=result["document_id"], error=str(cleanup_error))
		raise HTTPException(status_code=500, detail={"code": "PROCESSING_TRIGGER_FAILED",
													 "message": "Document uploaded but processing could not be started"})

	try:
		record_entitled_usage(
			action_key=ActionKey.UPLOAD_DOCUMENT.value,
			scope=business_mode_scope,
			metadata={"upload_size_bytes": len(content), "document_id": result["document_id"]},
		)
	except Exception as e:
		logger.error("Document upload usage recording failed", user_id=current_user.get("sub"),
					 business_id=business_id, document_id=result["document_id"], error=str(e))

	return {"success": True, "message": "Document uploaded successfully. Processing started.", "data": result}


@router.get("/me/documents", summary="List documents", description="List all documents for the current business.", )
@api_handler()
async def list_documents(page: int = 1, page_size: int = 20, current_user: dict = Depends(get_current_user),
						 service: DocumentService = Depends(get_document_service), ):
	"""List documents for current business."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	result=service.list_documents(business_id=business_id, page=page, page_size=min(page_size, 50))
	
	return {"success": True, "data": result}


@router.get("/me/documents/search", summary="Search documents by filename",
			description="Search uploaded documents by filename across all projects.", )
@api_handler()
async def search_documents(q: str = Query(..., min_length=2, description="Search query (min 2 chars)"),
						   current_user: dict = Depends(get_current_user),
						   service: DocumentService = Depends(get_document_service), ):
	"""Search documents by filename for the current business."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	result=service.search_documents(business_id=business_id, query=q)
	
	return {"success": True, "data": result}


@router.get("/me/documents/{document_id}", summary="Get document", description="Get details of a specific document.", )
@api_handler()
async def get_document(document_id: str, current_user: dict = Depends(get_current_user),
					   service: DocumentService = Depends(get_document_service), ):
	"""Get document details."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	doc=service.get_document(document_id, business_id)
	
	if not doc:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Document not found"})
	
	return {"success": True, "data": doc}


@router.get("/me/documents/{document_id}/parsed", summary="Get parsed document content",
			description="Get the markdown content of a parsed document.", )
@api_handler()
async def get_parsed_document(document_id: str, current_user: dict = Depends(get_current_user),
							  service: DocumentService = Depends(get_document_service), ):
	"""Get parsed markdown content."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	content=service.get_parsed_content(document_id, business_id)
	
	if content is None:
		raise HTTPException(status_code=404,
							detail={"code": "NOT_FOUND", "message": "Parsed content not found or still processing"})
	
	return {"success": True, "data": {"content": content}}


@router.delete("/me/documents/{document_id}", summary="Delete document", description="Delete a document.", )
@api_handler()
async def delete_document(document_id: str, current_user: dict = Depends(get_current_user),
						  service: DocumentService = Depends(get_document_service), ):
	"""Delete a document."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	try:
		deleted=service.delete_document(document_id, business_id)
	except DocumentDeletionCleanupError as e:
		logger.error("Document delete failed closed during cleanup", user_id=current_user.get("sub"),
					 business_id=business_id, document_id=document_id, error=str(e))
		raise HTTPException(status_code=500,
							detail={"code": "DELETE_CLEANUP_FAILED",
									"message": "Document could not be fully deleted. Please retry or contact support."})
	
	if not deleted:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Document not found"})
	
	logger.info("Document deleted", user_id=current_user.get("sub"), business_id=business_id, document_id=document_id)
	
	return {"success": True, "message": "Document deleted"}


# ═══════════════════════════════════════════════════════════════════════════════
# PROJECTS (Workspaces for Documents)
# ═══════════════════════════════════════════════════════════════════════════════

from pydantic import BaseModel


class CreateProjectRequest(BaseModel):
	name: str
	description: str=""
	tags: list[str]=[]


@router.get("/me/projects/with-documents", summary="List projects with documents",
			description="List all projects and their associated documents for the current business.", )
@api_handler()
async def list_projects_with_documents(
	current_user: dict = Depends(get_current_user),
	service: ProjectService = Depends(get_project_service),
	documents_limit: Optional[int] = Query(None, ge=0, le=25),
):
	"""List projects and nested documents for current business."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	result=service.list_projects_with_documents(business_id=business_id, documents_limit=documents_limit)
	return {"success": True, "data": result}


@router.post("/me/projects", status_code=status.HTTP_201_CREATED, summary="Create project",
			 description="Create a new project workspace.", )
@api_handler()
async def create_project(request: CreateProjectRequest, current_user: dict = Depends(get_current_user),
						 service: ProjectService = Depends(get_project_service), ):
	"""Create a new project."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	result=service.create_project(business_id=business_id, name=request.name, description=request.description,
								  tags=request.tags)
	return {"success": True, "data": result}


@router.delete("/me/projects/{project_id}", summary="Delete project", description="Delete a project workspace.", )
@api_handler()
async def delete_project(project_id: str, current_user: dict = Depends(get_current_user),
						 service: ProjectService = Depends(get_project_service), ):
	"""Delete a project."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	try:
		deleted=service.delete_project(project_id, business_id)
	except ValueError as e:
		raise HTTPException(status_code=400, detail={"code": "CANNOT_DELETE_DEFAULT", "message": str(e)})
	
	if not deleted:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Project not found"})
	
	return {"success": True, "message": "Project deleted"}


@router.get("/me/storage", summary="Get storage usage", description="Get storage usage for the current business.", )
@api_handler()
async def get_storage_usage(current_user: dict = Depends(get_current_user),
							service: DocumentService = Depends(get_document_service), ):
	"""Get storage usage for current business."""
	business_id=current_user.get("business_id")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	usage=service.get_storage_usage(business_id)
	
	return {"success": True, "data": usage}


# ═══════════════════════════════════════════════════════════════════════════════
# DEV/TEST ENDPOINTS (Remove in production)
# ═══════════════════════════════════════════════════════════════════════════════

@router.delete("/me/business", summary="[DEV] Delete my business",
			   description="Delete current user's business for testing. Remove in production!", )
@api_handler()
async def dev_delete_my_business(current_user: dict = Depends(get_current_user), ):
	"""
	DEV ONLY: Delete current user's business and reset their account.
	This allows re-testing the registration flow.
	"""
	from container import get_container
	from config.settings import get_settings
	
	settings=get_settings()
	
	# Only allow in development
	if settings.is_production:
		raise HTTPException(status_code=403,
							detail={"code": "NOT_ALLOWED", "message": "This endpoint is not available in production"})
	
	business_id=current_user.get("business_id")
	user_id=current_user.get("sub")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You don't have a business to delete"})
	
	container=get_container()
	
	# Delete business using adapter methods
	container.mongodb.delete_one("businesses", {"business_id": business_id})
	
	# Delete related data
	container.mongodb.db["enrichments"].delete_many({"business_id": business_id})
	
	# Unlink business from user
	container.mongodb.update_one("users", {"_id": user_id}, {"business_id": None}, upsert=False)
	
	logger.info("DEV: User deleted their business", user_id=user_id, business_id=business_id, )
	
	return {"success": True,
			"message": f"Business {business_id} deleted. Please log out and log back in to register a new business."}
