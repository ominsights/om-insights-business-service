"""
API Routes for Business Service.

All endpoints are prefixed with /v1/business.
Uses shared_layer for centralized exception handling and logging.
"""

import sys

sys.path.insert(0, '..')

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, status

from models.requests import (RegisterBusinessRequest, RegisterBusinessResponse, VerifyOTPRequest, VerifyOTPResponse,
                             UpdateBusinessRequest, BusinessResponse, ChangeStatusRequest, ChangeStatusResponse,
                             ToolConfigRequest, ToolsResponse, ErrorResponse, HealthResponse, ListBusinessesResponse,
                             BusinessStatsResponse, PhoneLookupResponse, )
from services.registration_service import RegistrationService
from services.verification_service import VerificationService
from services.profile_service import ProfileService
from services.status_service import StatusService
from services.tool_service import ToolService
from .dependencies import (get_registration_service, get_verification_service, get_profile_service, get_status_service,
                           get_tool_service, )
from shared_layer.logging import StructuredLogger
from shared_layer.exceptions import api_handler
from exceptions import (BusinessNotFoundException, BusinessAlreadyExistsException, InvalidStatusTransitionException, )

logger = StructuredLogger.get_logger("business-service")

router = APIRouter(prefix="/v1/business", tags=["business"])


# ═══════════════════════════════════════════════════════════════════════════════
# HEALTH CHECK
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/health", response_model=HealthResponse)
async def health_check():
    """Health check endpoint."""
    return HealthResponse(status="healthy", service="business-service", version="1.0.0", timestamp=datetime.utcnow(), )


# ═══════════════════════════════════════════════════════════════════════════════
# BUSINESS LIST & SEARCH
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("", response_model=ListBusinessesResponse,
    responses={200: {"description": "List of businesses with pagination"}, }, )
@api_handler()
async def list_businesses(page: int = 1, page_size: int = 10, status: Optional[str] = None,
        domain: Optional[str] = None, city: Optional[str] = None, search: Optional[str] = None,
        sort_by: str = "created_at", sort_order: str = "desc",
        service: ProfileService = Depends(get_profile_service), ):
    """
    List all businesses with optional filters and pagination.
    
    Query Parameters:
    - page: Page number (default: 1)
    - page_size: Items per page (default: 10, max: 100)
    - status: Filter by status (draft, pending, verified, live, suspended)
    - domain: Filter by domain (food_beverage, healthcare, services, retail)
    - city: Filter by city name (case-insensitive)
    - search: Search by business name or ID (case-insensitive)
    - sort_by: Sort field (default: created_at)
    - sort_order: Sort order - asc or desc (default: desc)
    """
    # Validate and limit page_size
    page_size = min(page_size, 100)
    page = max(page, 1)

    result = service.list_businesses(status=status, domain=domain, city=city, search=search, page=page,
        page_size=page_size, sort_by=sort_by, sort_order=sort_order, )

    logger.info("Listed businesses", page=page, page_size=page_size, total=result["total"],
        filters={"status": status, "domain": domain, "city": city, "search": search})

    return result


@router.get("/stats", response_model=BusinessStatsResponse,
    responses={200: {"description": "Business statistics for dashboard"}, }, )
@api_handler()
async def get_statistics(service: ProfileService = Depends(get_profile_service), ):
    """
    Get business statistics for admin dashboard.
    
    Returns:
    - Total businesses count
    - Count by status (draft, pending, verified, live, suspended)
    - Count by domain (food_beverage, healthcare, services, retail)
    - Recent registrations (today, this week, this month)
    """
    stats = service.get_statistics()

    logger.info("Retrieved business statistics", total=stats["total_businesses"])

    return stats


@router.get("/lookup/phone/{phone_number}", response_model=PhoneLookupResponse,
    responses={200: {"description": "Business lookup result"}, }, )
@api_handler()
async def lookup_by_phone(phone_number: str, service: ProfileService = Depends(get_profile_service), ):
    """
    Lookup business by WhatsApp phone number.
    
    Useful for support team to quickly find a business by their WhatsApp number.
    
    Path Parameters:
    - phone_number: WhatsApp number with country code (e.g., +919876543210)
    """
    result = service.lookup_by_phone(phone_number)

    if not result:
        logger.info("Phone lookup - not found", phone_number=phone_number)
        return PhoneLookupResponse(found=False)

    logger.info("Phone lookup - found", phone_number=phone_number, business_id=result["business_id"])

    return PhoneLookupResponse(**result)


# ═══════════════════════════════════════════════════════════════════════════════
# REGISTRATION
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/register", response_model=RegisterBusinessResponse, status_code=status.HTTP_201_CREATED,
    responses={400: {"model": ErrorResponse, "description": "Validation error"},
        409: {"model": ErrorResponse, "description": "Business already exists"}, }, )
@api_handler()
async def register_business(request: RegisterBusinessRequest,
        service: RegistrationService = Depends(get_registration_service), ):
    """
    Register a new business.
    
    This is the first step in the onboarding flow:
    1. Creates a business record in DRAFT status
    2. Sends OTP to the provided WhatsApp number
    3. Returns business_id for subsequent operations
    """
    try:
        response = await service.register(request)
        logger.info("Business registered", business_id=response.business_id, business_name=request.business_name, )
        return response

    except ValueError as e:
        raise BusinessAlreadyExistsException(whatsapp_number=request.whatsapp_number,
            existing_business_name=str(e).split(": ")[-1] if ": " in str(e) else "Unknown", )


# ═══════════════════════════════════════════════════════════════════════════════
# OTP VERIFICATION
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/verify-otp", response_model=VerifyOTPResponse,
    responses={400: {"model": ErrorResponse, "description": "Invalid OTP"},
        404: {"model": ErrorResponse, "description": "Business not found"}, }, )
@api_handler()
async def verify_otp(request: VerifyOTPRequest, service: VerificationService = Depends(get_verification_service), ):
    """
    Verify WhatsApp OTP.
    
    After successful verification:
    1. Business status changes to PENDING
    2. Phone mapping is created in MongoDB
    3. Welcome message is sent via WhatsApp
    """
    response = await service.verify_otp(request)

    if not response.success:
        logger.warning("OTP verification failed", business_id=request.business_id,
            attempts_remaining=response.attempts_remaining, )

    return response


@router.post("/{business_id}/resend-otp", response_model=dict,
    responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
@api_handler()
async def resend_otp(business_id: str, service: VerificationService = Depends(get_verification_service), ):
    """Resend OTP to business WhatsApp number."""
    success, message = await service.resend_otp(business_id)

    if not success:
        from exceptions import BusinessServiceException
        raise BusinessServiceException(message=message, stage="otp_resend", component="VerificationService",
            details={"business_id": business_id}, )

    return {"success": True, "message": message}


# ═══════════════════════════════════════════════════════════════════════════════
# PROFILE MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/{business_id}", response_model=BusinessResponse,
    responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
@api_handler()
async def get_business(business_id: str, service: ProfileService = Depends(get_profile_service), ):
    """Get business profile by ID."""
    profile = service.get_profile(business_id)

    if not profile:
        raise BusinessNotFoundException(business_id)

    return profile


@router.put("/{business_id}", response_model=BusinessResponse,
    responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
@api_handler()
async def update_business(business_id: str, request: UpdateBusinessRequest,
        service: ProfileService = Depends(get_profile_service), ):
    """Update business profile."""
    profile = service.update_profile(business_id, request)

    if not profile:
        raise BusinessNotFoundException(business_id)

    logger.info("Business updated", business_id=business_id)
    return profile


@router.delete("/{business_id}", responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
@api_handler()
async def delete_business(business_id: str, service: ProfileService = Depends(get_profile_service), ):
    """Soft delete a business."""
    deleted = service.delete_profile(business_id)

    if not deleted:
        raise BusinessNotFoundException(business_id)

    logger.info("Business deleted", business_id=business_id)
    return {"deleted": True, "business_id": business_id}


# ═══════════════════════════════════════════════════════════════════════════════
# STATUS MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/{business_id}/status", response_model=ChangeStatusResponse,
    responses={400: {"model": ErrorResponse, "description": "Invalid status transition"},
        404: {"model": ErrorResponse, "description": "Business not found"}, }, )
@api_handler()
async def change_status(business_id: str, request: ChangeStatusRequest,
        service: StatusService = Depends(get_status_service), ):
    """
    Change business status.
    
    Valid transitions:
    - DRAFT → PENDING, SUSPENDED
    - PENDING → VERIFIED, SUSPENDED
    - VERIFIED → LIVE, SUSPENDED
    - LIVE → SUSPENDED
    - SUSPENDED → DRAFT, PENDING, VERIFIED, LIVE
    """
    try:
        response = service.change_status(business_id, request)

        if not response:
            raise BusinessNotFoundException(business_id)

        logger.info("Business status changed", business_id=business_id, previous_status=response.previous_status.value,
            new_status=response.new_status.value, )
        return response

    except ValueError as e:
        # Get current status from the error message
        error_msg = str(e)
        current_status = error_msg.split(": ")[1].split(" →")[0] if ": " in error_msg else "unknown"
        raise InvalidStatusTransitionException(business_id=business_id, current_status=current_status,
            requested_status=request.new_status.value, )


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/{business_id}/tools", response_model=ToolsResponse,
    responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
@api_handler()
async def get_tools(business_id: str, service: ToolService = Depends(get_tool_service), ):
    """
    Get tool configuration for a business.
    
    Returns all available tools based on:
    - Universal tools (all businesses)
    - Domain tools (based on business domain)
    - Subdomain tools (based on business subdomain)
    - Custom tools (business-specific)
    - Disabled tools (excluded)
    """
    tools = service.get_tools(business_id)

    if not tools:
        raise BusinessNotFoundException(business_id)

    return tools


@router.post("/{business_id}/tools", response_model=ToolsResponse,
    responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
@api_handler()
async def update_tools(business_id: str, request: ToolConfigRequest,
        service: ToolService = Depends(get_tool_service), ):
    """
    Update tool configuration for a business.
    
    - enable_tools: Add to custom_tools or remove from disabled_tools
    - disable_tools: Add to disabled_tools
    """
    tools = service.update_tools(business_id, request)

    if not tools:
        raise BusinessNotFoundException(business_id)

    logger.info("Tools updated", business_id=business_id)
    return tools
