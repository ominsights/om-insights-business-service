"""
API Routes for Business Service.

All endpoints are prefixed with /v1/business
"""

import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status

from models.requests import (RegisterBusinessRequest, RegisterBusinessResponse, VerifyOTPRequest, VerifyOTPResponse,
                             UpdateBusinessRequest, BusinessResponse, ChangeStatusRequest, ChangeStatusResponse,
                             ToolConfigRequest, ToolsResponse, ErrorResponse, HealthResponse, )
from services.registration_service import RegistrationService
from services.verification_service import VerificationService
from services.profile_service import ProfileService
from services.status_service import StatusService
from services.tool_service import ToolService
from .dependencies import (get_registration_service, get_verification_service, get_profile_service, get_status_service,
                           get_tool_service, get_container, )

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/business", tags=["business"])


# ═══════════════════════════════════════════════════════════════════════════════
# HEALTH CHECK
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/health", response_model=HealthResponse)
async def health_check():
    """Health check endpoint."""
    return HealthResponse(status="healthy", service="business-service", version="1.0.0", timestamp=datetime.utcnow(), )


# ═══════════════════════════════════════════════════════════════════════════════
# REGISTRATION
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/register", response_model=RegisterBusinessResponse, status_code=status.HTTP_201_CREATED,
    responses={400: {"model": ErrorResponse, "description": "Validation error"},
        409: {"model": ErrorResponse, "description": "Business already exists"}, }, )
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
        logger.info(f"Business registered: {response.business_id}")
        return response

    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e), )


# ═══════════════════════════════════════════════════════════════════════════════
# OTP VERIFICATION
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/verify-otp", response_model=VerifyOTPResponse,
    responses={400: {"model": ErrorResponse, "description": "Invalid OTP"},
        404: {"model": ErrorResponse, "description": "Business not found"}, }, )
async def verify_otp(request: VerifyOTPRequest, service: VerificationService = Depends(get_verification_service), ):
    """
    Verify WhatsApp OTP.
    
    After successful verification:
    1. Business status changes to PENDING
    2. Phone mapping is created in DynamoDB
    3. Welcome message is sent via WhatsApp
    """
    response = await service.verify_otp(request)

    if not response.success:
        logger.warning(f"OTP verification failed for {request.business_id}")

    return response


@router.post("/{business_id}/resend-otp", response_model=dict,
    responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
async def resend_otp(business_id: str, service: VerificationService = Depends(get_verification_service), ):
    """Resend OTP to business WhatsApp number."""
    success, message = await service.resend_otp(business_id)

    if not success:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message, )

    return {"success": True, "message": message}


# ═══════════════════════════════════════════════════════════════════════════════
# PROFILE MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/{business_id}", response_model=BusinessResponse,
    responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
async def get_business(business_id: str, service: ProfileService = Depends(get_profile_service), ):
    """Get business profile by ID."""
    profile = service.get_profile(business_id)

    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Business not found: {business_id}", )

    return profile


@router.put("/{business_id}", response_model=BusinessResponse,
    responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
async def update_business(business_id: str, request: UpdateBusinessRequest,
        service: ProfileService = Depends(get_profile_service), ):
    """Update business profile."""
    profile = service.update_profile(business_id, request)

    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Business not found: {business_id}", )

    logger.info(f"Business updated: {business_id}")
    return profile


@router.delete("/{business_id}",
    responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
async def delete_business(business_id: str, service: ProfileService = Depends(get_profile_service), ):
    """Soft delete a business."""
    deleted = service.delete_profile(business_id)

    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Business not found: {business_id}", )

    logger.info(f"Business deleted: {business_id}")
    return {"deleted": True, "business_id": business_id}


# ═══════════════════════════════════════════════════════════════════════════════
# STATUS MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/{business_id}/status", response_model=ChangeStatusResponse,
    responses={400: {"model": ErrorResponse, "description": "Invalid status transition"},
        404: {"model": ErrorResponse, "description": "Business not found"}, }, )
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
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Business not found: {business_id}", )

        logger.info(f"Business status changed: {business_id} → {request.new_status}")
        return response

    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e), )


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/{business_id}/tools", response_model=ToolsResponse,
    responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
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
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Business not found: {business_id}", )

    return tools


@router.post("/{business_id}/tools", response_model=ToolsResponse,
    responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
async def update_tools(business_id: str, request: ToolConfigRequest,
        service: ToolService = Depends(get_tool_service), ):
    """
    Update tool configuration for a business.
    
    - enable_tools: Add to custom_tools or remove from disabled_tools
    - disable_tools: Add to disabled_tools
    """
    tools = service.update_tools(business_id, request)

    if not tools:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Business not found: {business_id}", )

    logger.info(f"Tools updated for business: {business_id}")
    return tools
