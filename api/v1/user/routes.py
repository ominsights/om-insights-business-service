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
from services.enrichment_service import EnrichmentService
from api.dependencies import (
    get_registration_service,
    get_verification_service,
    get_profile_service,
    get_tool_service,
    get_enrichment_service,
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
    description="Register a new business for the authenticated user.",
)
@api_handler()
async def register_business(
    request: RegisterBusinessRequest,
    current_user: dict = Depends(get_current_user),
    service: RegistrationService = Depends(get_registration_service),
    enrichment_service: EnrichmentService = Depends(get_enrichment_service),
):
    """Register a new business for the current user."""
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
        
        logger.info(
            "User registered business",
            component="UserRoutes",
            operation="register_business_complete",
            user_id=current_user["sub"],
            business_id=response.business_id,
        )
        
        # Trigger enrichment if website_url is provided
        website_url = getattr(request, 'website_url', None)
        google_url = getattr(request, 'google_business_url', None)
        
        if website_url:
            enrichment_service.trigger_enrichment(
                business_id=response.business_id,
                website_url=website_url,
                google_url=google_url,
            )
            logger.info(
                "Enrichment triggered for business",
                component="UserRoutes",
                operation="enrichment_triggered",
                business_id=response.business_id,
            )
        
        # Generate new tokens with business_id included
        access_token = container.auth_service._create_access_token(updated_user)
        refresh_token, _ = container.auth_service._create_refresh_token(updated_user)
        
        return {
            "success": True,
            "message": response.message,
            "data": {
                "business_id": response.business_id,
                "status": "enriching" if website_url else response.status.value,
                "next_step": "enrichment" if website_url else response.next_step,
                "otp_sent_to": response.otp_sent_to,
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
