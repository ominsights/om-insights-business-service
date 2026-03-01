"""
User Business API Routes.

Endpoints for business owners to manage their own business:
- Register their business
- View/update their business
- Verify WhatsApp
- View analytics

Uses shared_layer for logging and exception handling.
"""

import sys
sys.path.insert(0, '..')

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status

from models.requests import (
    RegisterBusinessRequest,
    RegisterBusinessResponse,
    VerifyOTPRequest,
    VerifyOTPResponse,
    UpdateBusinessRequest,
    BusinessResponse,
    ToolConfigRequest,
    ToolsResponse,
    RegisterWithEnrichmentRequest,
)
from services.registration_service import RegistrationService
from services.verification_service import VerificationService
from services.profile_service import ProfileService
from services.tool_service import ToolService
from services.tool_request_service import (
    ToolRequestService,
    CreateToolRequestInput,
    ToolRequestResponse,
    ToolRequestListResponse
)
from api.dependencies import (
    get_registration_service,
    get_verification_service,
    get_profile_service,
    get_tool_service,
    get_tool_request_service,
    get_document_service,
)
from api.v1.auth.dependencies import get_current_user, get_auth_container
from shared_layer.logging import StructuredLogger
from shared_layer.exceptions import api_handler
from exceptions import BusinessNotFoundException, BusinessAlreadyExistsException

logger = StructuredLogger.get_logger("business-service")

router = APIRouter(prefix="/businesses", tags=["user-business"])


# ═══════════════════════════════════════════════════════════════════════════════
# BUSINESS REGISTRATION (for authenticated users)
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    summary="Register business",
    description="Register a new business for the authenticated user. Business is immediately active.",
)
@api_handler()
async def register_business(
    request: RegisterBusinessRequest,
    current_user: dict = Depends(get_current_user),
    service: RegistrationService = Depends(get_registration_service),
):
    """
    Register a new business for the current user.
    
    SIMPLIFIED FLOW (Jan 2026):
    - Business is set to ACTIVE immediately after registration
    - No enrichment/crawling step - users get immediate access to tools
    - Website URL is optional and stored for future reference only
    """
    logger.info(
        "Registration request received",
        component="UserRoutes",
        operation="register_business",
        user_id=current_user.get("sub"),
        has_business_id=bool(current_user.get("business_id")),
        domain=request.domain,
        subdomain=request.subdomain
    )
    
    # Check if user already has a business
    if current_user.get("business_id"):
        logger.warning(
            "User already has a business",
            component="UserRoutes",
            operation="register_business_rejected",
            user_id=current_user.get("sub"),
            existing_business_id=current_user.get("business_id")
        )
        raise HTTPException(
            status_code=400,
            detail={
                "code": "BUSINESS_EXISTS",
                "message": "You already have a registered business"
            }
        )
    
    try:
        response = await service.register(request)
        
        # Link business to user
        container = get_auth_container()
        container.user_repo.link_business(
            current_user["sub"],
            response.business_id
        )
        
        # Get updated user and generate new tokens with business_id
        updated_user = container.user_repo.get_by_id(current_user["sub"])
        
        # SIMPLIFIED FLOW: Set business status to ACTIVE immediately
        # No enrichment step - users get immediate access to Query Interface + Tools
        from api.dependencies import get_container
        app_container = get_container()
        app_container.mongodb.update_one(
            "businesses",
            {"business_id": response.business_id},
            {"status": "active"}
        )
        
        logger.info(
            "User registered business - set to ACTIVE immediately",
            component="UserRoutes",
            operation="register_business_complete",
            user_id=current_user["sub"],
            business_id=response.business_id,
        )
        
        # Generate new tokens with business_id included
        access_token = container.auth_service._create_access_token(updated_user)
        refresh_token, _ = container.auth_service._create_refresh_token(updated_user)
        
        return {
            "success": True,
            "message": f"Welcome! Your business is ready. Start using AI tools now.",
            "data": {
                "business_id": response.business_id,
                "status": "active",  # Always active in simplified flow
                "next_step": "dashboard",  # Go straight to dashboard
                # Include new tokens with business_id
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "Bearer",
            }
        }
        
    except ValueError as e:
        logger.error(
            "Registration failed - business already exists",
            component="UserRoutes",
            operation="register_business_failed",
            user_id=current_user.get("sub"),
            error_message=str(e)[:200]
        )
        raise BusinessAlreadyExistsException(
            whatsapp_number=request.whatsapp_number,
            existing_business_name=str(e).split(": ")[-1] if ": " in str(e) else "Unknown",
        )


# ═══════════════════════════════════════════════════════════════════════════════
# MY BUSINESS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/me",
    response_model=BusinessResponse,
    summary="Get my business",
    description="Get the current user's business profile.",
)
@api_handler()
async def get_my_business(
    current_user: dict = Depends(get_current_user),
    service: ProfileService = Depends(get_profile_service),
):
    """Get current user's business."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You haven't registered a business yet"
            }
        )
    
    profile = service.get_profile(business_id)
    
    if not profile:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "Business not found"
            }
        )
    
    return profile


@router.put(
    "/me",
    response_model=BusinessResponse,
    summary="Update my business",
    description="Update the current user's business profile.",
)
@api_handler()
async def update_my_business(
    request: UpdateBusinessRequest,
    current_user: dict = Depends(get_current_user),
    service: ProfileService = Depends(get_profile_service),
):
    """Update current user's business."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You haven't registered a business yet"
            }
        )
    
    profile = service.update_profile(business_id, request)
    
    if not profile:
        raise BusinessNotFoundException(business_id)
    
    logger.info(
        "User updated business",
        user_id=current_user["sub"],
        business_id=business_id,
    )
    
    return profile


# ═══════════════════════════════════════════════════════════════════════════════
# WHATSAPP VERIFICATION
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/me/verify-whatsapp",
    summary="Initiate WhatsApp verification",
    description="Send OTP to WhatsApp number for verification.",
)
@api_handler()
async def verify_whatsapp(
    whatsapp: str,
    current_user: dict = Depends(get_current_user),
    service: VerificationService = Depends(get_verification_service),
):
    """Initiate WhatsApp verification for user's business."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You haven't registered a business yet"
            }
        )
    
    success, message = await service.resend_otp(business_id)
    
    if not success:
        raise HTTPException(status_code=400, detail={"message": message})
    
    return {
        "success": True,
        "message": "OTP sent to WhatsApp number",
        "data": {"expires_in": 600}
    }


@router.post(
    "/me/verify-whatsapp-otp",
    response_model=VerifyOTPResponse,
    summary="Verify WhatsApp OTP",
    description="Verify WhatsApp number with OTP.",
)
@api_handler()
async def verify_whatsapp_otp(
    request: VerifyOTPRequest,
    current_user: dict = Depends(get_current_user),
    service: VerificationService = Depends(get_verification_service),
):
    """Verify WhatsApp OTP for user's business."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You haven't registered a business yet"
            }
        )
    
    # Override business_id from token
    request.business_id = business_id
    
    response = await service.verify_otp(request)
    
    if not response.success:
        logger.warning(
            "WhatsApp OTP verification failed",
            user_id=current_user["sub"],
            business_id=business_id,
        )
    
    return response


# ═══════════════════════════════════════════════════════════════════════════════
# TOOLS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/me/tools",
    response_model=ToolsResponse,
    summary="Get my tools",
    description="Get tool configuration for current user's business.",
)
@api_handler()
async def get_my_tools(
    current_user: dict = Depends(get_current_user),
    service: ToolService = Depends(get_tool_service),
):
    """Get tools for current user's business."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You haven't registered a business yet"
            }
        )
    
    tools = service.get_tools(business_id)
    
    if not tools:
        raise BusinessNotFoundException(business_id)
    
    return tools


@router.post(
    "/me/tools",
    response_model=ToolsResponse,
    summary="Update my tools",
    description="Update tool configuration for current user's business.",
)
@api_handler()
async def update_my_tools(
    request: ToolConfigRequest,
    current_user: dict = Depends(get_current_user),
    service: ToolService = Depends(get_tool_service),
):
    """Update tools for current user's business."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You haven't registered a business yet"
            }
        )
    
    tools = service.update_tools(business_id, request)
    
    if not tools:
        raise BusinessNotFoundException(business_id)
    
    logger.info(
        "User updated tools",
        user_id=current_user["sub"],
        business_id=business_id,
    )
    
    return tools


# ═══════════════════════════════════════════════════════════════════════════════
# ANALYTICS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/me/analytics",
    summary="Get my analytics",
    description="Get analytics for current user's business.",
)
@api_handler()
async def get_my_analytics(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    """Get analytics for current user's business."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You haven't registered a business yet"
            }
        )
    
    # TODO: Implement analytics service
    # For now, return placeholder data
    return {
        "success": True,
        "data": {
            "period": {
                "start_date": start_date or "2025-01-01",
                "end_date": end_date or "2025-01-30"
            },
            "summary": {
                "total_conversations": 0,
                "total_messages": 0,
                "unique_customers": 0,
                "avg_response_time_ms": 0,
                "satisfaction_score": 0
            },
            "daily_stats": [],
            "top_questions": [],
            "channel_breakdown": {
                "whatsapp": 0,
                "web": 0
            }
        }
    }


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL REQUESTS
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/me/tool-requests",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    summary="Submit tool request",
    description="Submit a request for a new tool. This helps us understand what tools you need.",
)
@api_handler()
async def create_tool_request(
    request: CreateToolRequestInput,
    current_user: dict = Depends(get_current_user),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """
    Submit a tool request.
    
    This is part of our feedback flywheel - tell us what tools you need,
    and we'll build them based on demand across all businesses.
    """
    business_id = current_user.get("business_id")
    user_id = current_user.get("sub")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    try:
        result = service.create_request(
            user_id=user_id,
            business_id=business_id,
            input_data=request
        )
        
        logger.info(
            "Tool request submitted",
            user_id=user_id,
            business_id=business_id,
            request_id=result.request_id
        )
        
        return {
            "success": True,
            "message": "Tool request submitted successfully. We'll review it soon!",
            "data": result.model_dump()
        }
        
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_REQUEST",
                "message": str(e)
            }
        )


@router.get(
    "/me/tool-requests",
    response_model=ToolRequestListResponse,
    summary="List my tool requests",
    description="Get all tool requests submitted by your business.",
)
@api_handler()
async def list_my_tool_requests(
    status_filter: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    current_user: dict = Depends(get_current_user),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """List tool requests for current user's business."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    return service.list_my_requests(
        business_id=business_id,
        status=status_filter,
        page=page,
        page_size=min(page_size, 50)  # Cap at 50
    )


@router.get(
    "/me/tool-requests/{request_id}",
    summary="Get tool request",
    description="Get details of a specific tool request.",
)
@api_handler()
async def get_tool_request(
    request_id: str,
    current_user: dict = Depends(get_current_user),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """Get a specific tool request."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    result = service.get_request(request_id, business_id)
    
    if not result:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NOT_FOUND",
                "message": "Tool request not found"
            }
        )
    
    return {
        "success": True,
        "data": result.model_dump()
    }


@router.delete(
    "/me/tool-requests/{request_id}",
    summary="Delete tool request",
    description="Delete a pending tool request (only your own).",
)
@api_handler()
async def delete_tool_request(
    request_id: str,
    current_user: dict = Depends(get_current_user),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """Delete a tool request (only pending, only own)."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    try:
        deleted = service.delete_request(request_id, business_id)
        
        if not deleted:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "NOT_FOUND",
                    "message": "Tool request not found"
                }
            )
        
        return {
            "success": True,
            "message": "Tool request deleted"
        }
        
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_OPERATION",
                "message": str(e)
            }
        )


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL REQUEST DISCOVERY (See what others requested, upvote)
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/tool-requests/discover",
    response_model=ToolRequestListResponse,
    summary="Discover tool requests",
    description="See tool requests from other businesses. Upvote ones you want too!",
)
@api_handler()
async def discover_tool_requests(
    page: int = 1,
    page_size: int = 20,
    current_user: dict = Depends(get_current_user),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """
    Discover tool requests from other businesses.
    
    Shows pending requests sorted by upvotes.
    Upvote requests you want to help prioritize them!
    """
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    return service.list_all_requests(
        current_business_id=business_id,
        page=page,
        page_size=min(page_size, 50)
    )


@router.post(
    "/tool-requests/{request_id}/upvote",
    summary="Upvote tool request",
    description="Upvote a tool request to help prioritize it.",
)
@api_handler()
async def upvote_tool_request(
    request_id: str,
    current_user: dict = Depends(get_current_user),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """Upvote a tool request."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    try:
        result = service.upvote_request(request_id, business_id)
        
        if not result:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "ALREADY_UPVOTED",
                    "message": "You've already upvoted this request"
                }
            )
        
        return {
            "success": True,
            "message": "Upvote added!",
            "data": result.model_dump()
        }
        
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_OPERATION",
                "message": str(e)
            }
        )


@router.delete(
    "/tool-requests/{request_id}/upvote",
    summary="Remove upvote",
    description="Remove your upvote from a tool request.",
)
@api_handler()
async def remove_upvote(
    request_id: str,
    current_user: dict = Depends(get_current_user),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """Remove upvote from a tool request."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    result = service.remove_upvote(request_id, business_id)
    
    if not result:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "NOT_UPVOTED",
                "message": "You haven't upvoted this request"
            }
        )
    
    return {
        "success": True,
        "message": "Upvote removed",
        "data": result.model_dump()
    }



# ═══════════════════════════════════════════════════════════════════════════════
# TOOL CATALOG (Read from MongoDB - Tools as Data)
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/me/tool-catalog",
    summary="Get tool catalog",
    description="Get all available tools for your business based on domain and subscription tier.",
)
@api_handler()
async def get_tool_catalog(
    category: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
    profile_service: ProfileService = Depends(get_profile_service),
):
    """
    Get tool catalog for current business.
    
    Returns all tools with availability based on:
    - Business domain (food_beverage, healthcare, etc.)
    - Subscription tier (free, pro, enterprise)
    
    Tools are loaded from MongoDB (Tools as Data pattern).
    """
    from api.dependencies import get_container
    
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    # Get business to determine domain and tier
    business = profile_service.get_profile(business_id)
    if not business:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "BUSINESS_NOT_FOUND",
                "message": "Business not found"
            }
        )
    
    # Get tier from business plan
    business_tier = getattr(business, 'plan', 'starter')
    tier_mapping = {
        'starter': 'free',
        'professional': 'pro',
        'enterprise': 'enterprise'
    }
    user_tier = tier_mapping.get(business_tier, 'free')
    
    # Get domain from business
    business_domain = getattr(business, 'domain', 'all')
    
    # Query tools from MongoDB using db directly for complex queries
    container = get_container()
    tools_collection = container.mongodb.db["tools"]
    
    # Build query - tools for this domain OR universal tools
    query = {
        "enabled": True,
        "$or": [
            {"vertical": business_domain},
            {"vertical": "all"}
        ]
    }
    
    if category:
        query["category"] = category
    
    # Get tools
    cursor = tools_collection.find(query).sort("display_order", 1)
    
    tools = []
    available_count = 0
    locked_count = 0
    
    tier_hierarchy = {
        "free": ["free"],
        "pro": ["free", "pro"],
        "enterprise": ["free", "pro", "enterprise"]
    }
    allowed_tiers = tier_hierarchy.get(user_tier, ["free"])
    
    for doc in cursor:
        tool_tier = doc.get("tier", "free")
        is_available = tool_tier in allowed_tiers
        
        tools.append({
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
            "tags": doc.get("tags", []),
        })
        
        if is_available:
            available_count += 1
        else:
            locked_count += 1
    
    # If no tools in DB, return default tools
    if not tools:
        tools = _get_default_tools(user_tier, business_domain)
        available_count = sum(1 for t in tools if t["available"])
        locked_count = len(tools) - available_count
    
    return {
        "success": True,
        "tools": tools,
        "business_tier": user_tier,
        "business_domain": business_domain,
        "total_available": available_count,
        "total_locked": locked_count
    }


@router.get(
    "/me/tool-catalog/{tool_slug}",
    summary="Get tool details",
    description="Get detailed information about a specific tool.",
)
@api_handler()
async def get_tool_details(
    tool_slug: str,
    current_user: dict = Depends(get_current_user),
    profile_service: ProfileService = Depends(get_profile_service),
):
    """Get detailed tool information including input/output schema."""
    from api.dependencies import get_container
    
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    # Get business tier
    business = profile_service.get_profile(business_id)
    business_tier = getattr(business, 'plan', 'starter') if business else 'starter'
    tier_mapping = {'starter': 'free', 'professional': 'pro', 'enterprise': 'enterprise'}
    user_tier = tier_mapping.get(business_tier, 'free')
    
    # Query tool from MongoDB using db directly
    container = get_container()
    tool = container.mongodb.db["tools"].find_one({"slug": tool_slug, "enabled": True})
    
    if not tool:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "TOOL_NOT_FOUND",
                "message": f"Tool '{tool_slug}' not found"
            }
        )
    
    # Check availability
    tier_hierarchy = {
        "free": ["free"],
        "pro": ["free", "pro"],
        "enterprise": ["free", "pro", "enterprise"]
    }
    allowed_tiers = tier_hierarchy.get(user_tier, ["free"])
    tool_tier = tool.get("tier", "free")
    is_available = tool_tier in allowed_tiers
    
    return {
        "success": True,
        "tool": {
            "tool_id": tool.get("_id", ""),
            "name": tool.get("name", ""),
            "slug": tool.get("slug", ""),
            "description": tool.get("description", ""),
            "short_description": tool.get("short_description", ""),
            "category": tool.get("category", ""),
            "tier": tool_tier,
            "icon": tool.get("icon", "tool"),
            "is_featured": tool.get("is_featured", False),
            "available": is_available,
            "tags": tool.get("tags", []),
            "input_schema": tool.get("input_schema", {}),
            "output_schema": tool.get("output_schema", {}),
            "analytics": {
                "total_executions": tool.get("analytics", {}).get("total_executions", 0),
                "success_rate": tool.get("analytics", {}).get("success_rate", 0),
                "avg_latency_ms": tool.get("analytics", {}).get("avg_latency_ms", 0),
            }
        }
    }


def _get_default_tools(user_tier: str, domain: str) -> list:
    """
    Get default tools when MongoDB has no tools seeded.
    
    This is a fallback - in production, tools should be in MongoDB.
    Primary verticals: Legal (lawyers) and CA (chartered accountants)
    """
    tier_hierarchy = {
        "free": ["free"],
        "pro": ["free", "pro"],
        "enterprise": ["free", "pro", "enterprise"]
    }
    allowed_tiers = tier_hierarchy.get(user_tier, ["free"])
    
    # Universal tools (all domains) - FREE TIER
    tools = [
        {
            "tool_id": "tool_document_search",
            "name": "Document Search",
            "slug": "document_search",
            "description": "Search across all your uploaded documents using natural language",
            "short_description": "Search your documents",
            "category": "search",
            "tier": "free",
            "icon": "search",
            "is_featured": True,
            "available": "free" in allowed_tiers,
            "tags": ["search", "documents", "semantic"]
        },
        {
            "tool_id": "tool_document_summary",
            "name": "Document Summary",
            "slug": "document_summary",
            "description": "Get a concise summary of any document",
            "short_description": "Summarize documents",
            "category": "analysis",
            "tier": "free",
            "icon": "file-text",
            "is_featured": True,
            "available": "free" in allowed_tiers,
            "tags": ["summary", "documents", "analysis"]
        },
        {
            "tool_id": "tool_client_lookup",
            "name": "Client Lookup",
            "slug": "client_lookup",
            "description": "Find information about a specific client from your documents",
            "short_description": "Find client info",
            "category": "lookup",
            "tier": "free",
            "icon": "user-search",
            "is_featured": True,
            "available": "free" in allowed_tiers,
            "tags": ["client", "lookup", "search"]
        },
    ]
    
    # Domain-specific tools
    if domain == "legal":
        tools.extend([
            {
                "tool_id": "tool_precedent_finder",
                "name": "Precedent Finder",
                "slug": "precedent_finder",
                "description": "Find relevant case precedents and judgments",
                "short_description": "Find case precedents",
                "category": "search",
                "tier": "pro",
                "icon": "scale",
                "is_featured": True,
                "available": "pro" in allowed_tiers,
                "tags": ["precedent", "cases", "legal"]
            },
            {
                "tool_id": "tool_statute_lookup",
                "name": "Statute Lookup",
                "slug": "statute_lookup",
                "description": "Find relevant sections of law and statutes",
                "short_description": "Find legal provisions",
                "category": "lookup",
                "tier": "pro",
                "icon": "book-open",
                "is_featured": True,
                "available": "pro" in allowed_tiers,
                "tags": ["statute", "law", "legal"]
            },
            {
                "tool_id": "tool_contract_analyzer",
                "name": "Contract Analyzer",
                "slug": "contract_analyzer",
                "description": "Analyze contracts for key clauses and risks",
                "short_description": "Analyze contracts",
                "category": "analysis",
                "tier": "pro",
                "icon": "file-contract",
                "is_featured": True,
                "available": "pro" in allowed_tiers,
                "tags": ["contract", "analysis", "legal"]
            },
            {
                "tool_id": "tool_draft_generator",
                "name": "Draft Generator",
                "slug": "draft_generator",
                "description": "Generate legal document drafts",
                "short_description": "Generate legal drafts",
                "category": "generation",
                "tier": "pro",
                "icon": "edit",
                "is_featured": True,
                "available": "pro" in allowed_tiers,
                "tags": ["draft", "generation", "legal"]
            },
        ])
    elif domain == "ca":
        tools.extend([
            {
                "tool_id": "tool_gst_lookup",
                "name": "GST Rules Lookup",
                "slug": "gst_lookup",
                "description": "Find GST rules, rates, and compliance requirements",
                "short_description": "GST rules & rates",
                "category": "lookup",
                "tier": "pro",
                "icon": "receipt-tax",
                "is_featured": True,
                "available": "pro" in allowed_tiers,
                "tags": ["gst", "tax", "compliance"]
            },
            {
                "tool_id": "tool_income_tax_lookup",
                "name": "Income Tax Lookup",
                "slug": "income_tax_lookup",
                "description": "Find income tax provisions and deductions",
                "short_description": "Income tax provisions",
                "category": "lookup",
                "tier": "pro",
                "icon": "calculator",
                "is_featured": True,
                "available": "pro" in allowed_tiers,
                "tags": ["income_tax", "tax", "deductions"]
            },
            {
                "tool_id": "tool_compliance_tracker",
                "name": "Compliance Tracker",
                "slug": "compliance_tracker",
                "description": "Track compliance deadlines for filings",
                "short_description": "Track filing deadlines",
                "category": "lookup",
                "tier": "pro",
                "icon": "calendar-check",
                "is_featured": True,
                "available": "pro" in allowed_tiers,
                "tags": ["compliance", "deadlines", "filing"]
            },
            {
                "tool_id": "tool_financial_analyzer",
                "name": "Financial Statement Analyzer",
                "slug": "financial_analyzer",
                "description": "Analyze financial statements",
                "short_description": "Analyze financials",
                "category": "analysis",
                "tier": "pro",
                "icon": "chart-line",
                "is_featured": True,
                "available": "pro" in allowed_tiers,
                "tags": ["financial", "analysis", "statements"]
            },
        ])
    
    return tools


# ═══════════════════════════════════════════════════════════════════════════════
# DOCUMENTS (Upload, List, Delete)
# ═══════════════════════════════════════════════════════════════════════════════

from fastapi import File, UploadFile
from services.document_service import DocumentService


@router.post(
    "/me/documents",
    status_code=status.HTTP_201_CREATED,
    summary="Upload document",
    description="Upload a document for RAG processing. Supported: PDF, DOC, DOCX, TXT (max 10MB).",
)
@api_handler()
async def upload_document(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    """
    Upload a document for the current business.
    
    Documents are stored in S3 (or local storage in dev) and metadata
    is saved to MongoDB. Documents will be processed for RAG.
    """
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    # Validate file type
    allowed_types = [
        "application/pdf",
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "text/plain"
    ]
    allowed_extensions = [".pdf", ".doc", ".docx", ".txt"]
    
    filename = file.filename or "document"
    file_ext = "." + filename.split(".")[-1].lower() if "." in filename else ""
    
    if file.content_type not in allowed_types and file_ext not in allowed_extensions:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_FILE_TYPE",
                "message": "Only PDF, DOC, DOCX, and TXT files are supported"
            }
        )
    
    # Read file content
    content = await file.read()
    
    # Validate file size (10MB max)
    max_size = 10 * 1024 * 1024  # 10MB
    if len(content) > max_size:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "FILE_TOO_LARGE",
                "message": "File size exceeds 10MB limit"
            }
        )
    
    try:
        result = service.upload_document(
            business_id=business_id,
            filename=filename,
            content=content,
            mime_type=file.content_type or "application/octet-stream",
        )
        
        logger.info(
            "Document uploaded",
            user_id=current_user.get("sub"),
            business_id=business_id,
            document_id=result["document_id"],
            filename=filename
        )
        
        return {
            "success": True,
            "message": "Document uploaded successfully",
            "data": result
        }
        
    except Exception as e:
        logger.error(
            "Document upload failed",
            user_id=current_user.get("sub"),
            business_id=business_id,
            error=str(e)
        )
        raise HTTPException(
            status_code=500,
            detail={
                "code": "UPLOAD_FAILED",
                "message": "Failed to upload document"
            }
        )


@router.get(
    "/me/documents",
    summary="List documents",
    description="List all documents for the current business.",
)
@api_handler()
async def list_documents(
    page: int = 1,
    page_size: int = 20,
    current_user: dict = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    """List documents for current business."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    result = service.list_documents(
        business_id=business_id,
        page=page,
        page_size=min(page_size, 50)
    )
    
    return {
        "success": True,
        "data": result
    }


@router.get(
    "/me/documents/{document_id}",
    summary="Get document",
    description="Get details of a specific document.",
)
@api_handler()
async def get_document(
    document_id: str,
    current_user: dict = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    """Get document details."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    doc = service.get_document(document_id, business_id)
    
    if not doc:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NOT_FOUND",
                "message": "Document not found"
            }
        )
    
    return {
        "success": True,
        "data": doc
    }


@router.delete(
    "/me/documents/{document_id}",
    summary="Delete document",
    description="Delete a document.",
)
@api_handler()
async def delete_document(
    document_id: str,
    current_user: dict = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    """Delete a document."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    deleted = service.delete_document(document_id, business_id)
    
    if not deleted:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NOT_FOUND",
                "message": "Document not found"
            }
        )
    
    logger.info(
        "Document deleted",
        user_id=current_user.get("sub"),
        business_id=business_id,
        document_id=document_id
    )
    
    return {
        "success": True,
        "message": "Document deleted"
    }


@router.get(
    "/me/storage",
    summary="Get storage usage",
    description="Get storage usage for the current business.",
)
@api_handler()
async def get_storage_usage(
    current_user: dict = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    """Get storage usage for current business."""
    business_id = current_user.get("business_id")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    usage = service.get_storage_usage(business_id)
    
    return {
        "success": True,
        "data": usage
    }


# ═══════════════════════════════════════════════════════════════════════════════
# DEV/TEST ENDPOINTS (Remove in production)
# ═══════════════════════════════════════════════════════════════════════════════

@router.delete(
    "/me/business",
    summary="[DEV] Delete my business",
    description="Delete current user's business for testing. Remove in production!",
)
@api_handler()
async def dev_delete_my_business(
    current_user: dict = Depends(get_current_user),
):
    """
    DEV ONLY: Delete current user's business and reset their account.
    This allows re-testing the registration flow.
    """
    from api.dependencies import get_container
    from config.settings import get_settings
    
    settings = get_settings()
    
    # Only allow in development
    if settings.is_production:
        raise HTTPException(
            status_code=403,
            detail={"code": "NOT_ALLOWED", "message": "This endpoint is not available in production"}
        )
    
    business_id = current_user.get("business_id")
    user_id = current_user.get("sub")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "NO_BUSINESS", "message": "You don't have a business to delete"}
        )
    
    container = get_container()
    
    # Delete business using adapter methods
    container.mongodb.delete_one("businesses", {"business_id": business_id})
    
    # Delete related data
    # Note: delete_many not available, so we use the db directly
    container.mongodb.db["phone_mappings"].delete_many({"business_id": business_id})
    container.mongodb.db["verifications"].delete_many({"business_id": business_id})
    container.mongodb.db["enrichments"].delete_many({"business_id": business_id})
    
    # Unlink business from user
    container.mongodb.update_one("users", {"user_id": user_id}, {"business_id": None})
    
    logger.info(
        "DEV: User deleted their business",
        user_id=user_id,
        business_id=business_id,
    )
    
    return {
        "success": True,
        "message": f"Business {business_id} deleted. Please log out and log back in to register a new business."
    }
