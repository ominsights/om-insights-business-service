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

from models.requests import (RegisterBusinessRequest, RegisterBusinessResponse,
                             UpdateBusinessRequest, BusinessResponse, ChangeStatusRequest, ChangeStatusResponse,
                             ToolConfigRequest, ToolsResponse, ErrorResponse, HealthResponse, ListBusinessesResponse,
                             BusinessStatsResponse, PhoneLookupResponse, )
from services.registration_service import RegistrationService
from services.profile_service import ProfileService
from services.status_service import StatusService
from services.tool_service import ToolService
from .dependencies import (get_registration_service, get_profile_service, get_status_service,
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
    """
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
    """Get business statistics for admin dashboard."""
    stats = service.get_statistics()
    logger.info("Retrieved business statistics", total=stats["total_businesses"])
    return stats


@router.get("/lookup/phone/{phone_number}", response_model=PhoneLookupResponse,
    responses={200: {"description": "Business lookup result"}, }, )
@api_handler()
async def lookup_by_phone(phone_number: str, service: ProfileService = Depends(get_profile_service), ):
    """
    Lookup business by phone number.
    
    Useful for support team to quickly find a business by their phone number.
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
    
    Creates a business record and sets it to ACTIVE immediately.
    """
    try:
        response = await service.register(request)
        logger.info("Business registered", business_id=response.business_id, business_name=request.business_name, )
        return response

    except ValueError as e:
        raise BusinessAlreadyExistsException(identifier=request.phone,
            existing_business_name=str(e).split(": ")[-1] if ": " in str(e) else "Unknown", )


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
    """Change business status."""
    try:
        response = service.change_status(business_id, request)
        if not response:
            raise BusinessNotFoundException(business_id)
        logger.info("Business status changed", business_id=business_id, previous_status=response.previous_status.value,
            new_status=response.new_status.value, )
        return response
    except ValueError as e:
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
    """Get tool configuration for a business."""
    tools = service.get_tools(business_id)
    if not tools:
        raise BusinessNotFoundException(business_id)
    return tools


@router.post("/{business_id}/tools", response_model=ToolsResponse,
    responses={404: {"model": ErrorResponse, "description": "Business not found"}, }, )
@api_handler()
async def update_tools(business_id: str, request: ToolConfigRequest,
        service: ToolService = Depends(get_tool_service), ):
    """Update tool configuration for a business."""
    tools = service.update_tools(business_id, request)
    if not tools:
        raise BusinessNotFoundException(business_id)
    logger.info("Tools updated", business_id=business_id)
    return tools
