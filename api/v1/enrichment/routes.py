"""
Enrichment API Routes.

Endpoints for business enrichment workflow:
- GET /v1/businesses/me/enrichment - Get enrichment status and AI data
- PUT /v1/businesses/me/enrichment - Submit reviewed data
- POST /v1/businesses/me/go-live - Activate business
- POST /v1/businesses/me/enrichment/retry - Retry failed enrichment
"""

import sys
sys.path.insert(0, '..')

from typing import List
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form

from models.requests import (
    EnrichmentDataResponse,
    SubmitEnrichmentRequest,
    SubmitEnrichmentResponse,
    GoLiveResponse,
)
from services.enrichment_service import EnrichmentService
from api.v1.auth.dependencies import get_current_user
from api.dependencies import get_enrichment_service
from shared_layer.logging import StructuredLogger
from shared_layer.exceptions import api_handler, OmInsightsException
from enrichment.file_storage import FileStorageException

logger = StructuredLogger.get_logger("business-service")

router = APIRouter(tags=["enrichment"])


def _get_business_id(current_user: dict) -> str:
    """Extract and validate business_id from current user."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You haven't registered a business yet"
            }
        )
    return business_id


# ═══════════════════════════════════════════════════════════════════════════════
# GET ENRICHMENT STATUS & DATA
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/businesses/me/enrichment",
    response_model=EnrichmentDataResponse,
    summary="Get enrichment status",
    description="Get the current enrichment status and AI-generated data for review.",
)
@api_handler()
async def get_enrichment_data(
    current_user: dict = Depends(get_current_user),
    service: EnrichmentService = Depends(get_enrichment_service),
):
    """
    Get enrichment status and AI-generated data.
    
    Returns:
    - status: pending, in_progress, completed, or failed
    - progress: Individual task progress (website_crawl, google_parse, etc.)
    - ai_data: AI-generated description, FAQs, services, etc.
    - sources: Information about data sources used
    """
    business_id = _get_business_id(current_user)
    
    logger.info(
        "Getting enrichment status",
        component="EnrichmentRoutes",
        operation="get_enrichment_data",
        business_id=business_id
    )
    
    result = service.get_enrichment_status(business_id)
    
    if not result:
        logger.warning(
            "Enrichment data not found",
            component="EnrichmentRoutes",
            operation="get_enrichment_data",
            business_id=business_id
        )
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NOT_FOUND",
                "message": "Enrichment data not found"
            }
        )
    
    return EnrichmentDataResponse(**result)


# ═══════════════════════════════════════════════════════════════════════════════
# SUBMIT VERIFIED DATA
# ═══════════════════════════════════════════════════════════════════════════════

@router.put(
    "/businesses/me/enrichment",
    response_model=SubmitEnrichmentResponse,
    summary="Submit verified data",
    description="Submit user-reviewed and edited enrichment data.",
)
@api_handler()
async def submit_enrichment_data(
    request: SubmitEnrichmentRequest,
    current_user: dict = Depends(get_current_user),
    service: EnrichmentService = Depends(get_enrichment_service),
):
    """
    Submit user-verified enrichment data.
    
    After reviewing the AI-generated data, users can edit and submit
    their verified business information. This updates the business
    status to 'verified'.
    """
    business_id = _get_business_id(current_user)
    
    logger.info(
        "Submitting enrichment data",
        component="EnrichmentRoutes",
        operation="submit_enrichment_data",
        business_id=business_id
    )
    
    result = service.submit_verified_data(
        business_id=business_id,
        verified_data=request.model_dump(exclude_none=True),
    )
    
    if not result:
        logger.error(
            "Failed to submit verified data",
            component="EnrichmentRoutes",
            operation="submit_enrichment_data_failed",
            business_id=business_id
        )
        raise HTTPException(
            status_code=400,
            detail={
                "code": "SUBMIT_FAILED",
                "message": "Failed to submit verified data"
            }
        )
    
    logger.info(
        "Enrichment data submitted successfully",
        component="EnrichmentRoutes",
        operation="submit_enrichment_data_complete",
        business_id=business_id,
    )
    
    return SubmitEnrichmentResponse(
        success=True,
        message="Profile verified successfully",
        data=result,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# GO LIVE
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/businesses/me/go-live",
    response_model=GoLiveResponse,
    summary="Go live",
    description="Activate the business and start serving customers.",
)
@api_handler()
async def go_live(
    current_user: dict = Depends(get_current_user),
    service: EnrichmentService = Depends(get_enrichment_service),
):
    """
    Activate the business (change status to LIVE).
    
    Prerequisites:
    - Business must have verified_data (submitted via PUT /enrichment)
    - Business status must be 'verified'
    
    After going live:
    - WhatsApp AI assistant becomes active
    - Business appears in search results
    """
    business_id = _get_business_id(current_user)
    
    logger.info(
        "Go live request",
        component="EnrichmentRoutes",
        operation="go_live",
        business_id=business_id
    )
    
    result = service.go_live(business_id)
    
    if not result:
        logger.error(
            "Go live failed",
            component="EnrichmentRoutes",
            operation="go_live_failed",
            business_id=business_id
        )
        raise HTTPException(
            status_code=400,
            detail={
                "code": "GO_LIVE_FAILED",
                "message": "Failed to activate business. Ensure you have submitted verified data."
            }
        )
    
    logger.info(
        "Business went live",
        component="EnrichmentRoutes",
        operation="go_live_complete",
        business_id=business_id,
    )
    
    return GoLiveResponse(
        success=True,
        message="Your business is now live!",
        data=result,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# RETRY ENRICHMENT
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/businesses/me/enrichment/retry",
    summary="Retry enrichment",
    description="Retry failed enrichment process.",
)
@api_handler()
async def retry_enrichment(
    current_user: dict = Depends(get_current_user),
    service: EnrichmentService = Depends(get_enrichment_service),
):
    """
    Retry failed enrichment.
    
    Use this if the initial enrichment failed due to:
    - Website unreachable
    - Google page blocked
    - Timeout issues
    """
    business_id = _get_business_id(current_user)
    
    logger.info(
        "Retry enrichment request",
        component="EnrichmentRoutes",
        operation="retry_enrichment",
        business_id=business_id
    )
    
    success = service.retry_enrichment(business_id)
    
    if not success:
        logger.error(
            "Retry enrichment failed",
            component="EnrichmentRoutes",
            operation="retry_enrichment_failed",
            business_id=business_id
        )
        raise HTTPException(
            status_code=400,
            detail={
                "code": "RETRY_FAILED",
                "message": "Failed to retry enrichment"
            }
        )
    
    logger.info(
        "Enrichment retry started",
        component="EnrichmentRoutes",
        operation="retry_enrichment_started",
        business_id=business_id,
    )
    
    return {
        "success": True,
        "message": "Enrichment retry started",
        "data": {
            "business_id": business_id,
            "status": "enriching"
        }
    }


# ═══════════════════════════════════════════════════════════════════════════════
# UPLOAD DOCUMENTS
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/businesses/me/documents",
    summary="Upload document",
    description="Upload a document (PDF, image) for enrichment.",
)
@api_handler()
async def upload_document(
    file: UploadFile = File(..., description="Document file (PDF, PNG, JPG)"),
    current_user: dict = Depends(get_current_user),
    service: EnrichmentService = Depends(get_enrichment_service),
):
    """
    Upload a document for business enrichment.
    
    Supported formats:
    - PDF (menus, price lists, brochures)
    - PNG/JPG (menu images, photos)
    
    Limits:
    - Max file size: 10MB
    - Max files per business: 5
    """
    business_id = _get_business_id(current_user)
    
    logger.info(
        "Document upload request",
        component="EnrichmentRoutes",
        operation="upload_document",
        business_id=business_id,
        content_type=file.content_type
    )
    
    # Read file content
    content = await file.read()
    
    try:
        document = await service.upload_document(
            business_id=business_id,
            file_content=content,
            filename=file.filename or "document",
            content_type=file.content_type or "application/octet-stream",
        )
        
        logger.info(
            "Document uploaded successfully",
            component="EnrichmentRoutes",
            operation="upload_document_complete",
            business_id=business_id,
            document_id=document.document_id,
            size_bytes=document.size_bytes
        )
        
        return {
            "success": True,
            "message": "Document uploaded successfully",
            "data": {
                "document_id": document.document_id,
                "filename": document.filename,
                "url": document.url,
                "size_bytes": document.size_bytes,
            }
        }
        
    except FileStorageException as e:
        logger.warning(
            "Document upload failed",
            component="EnrichmentRoutes",
            operation="upload_document_failed",
            business_id=business_id,
            error_code=e.error_code,
            error_message=str(e)[:200]
        )
        raise HTTPException(
            status_code=400,
            detail={
                "code": e.error_code or "UPLOAD_FAILED",
                "message": str(e)
            }
        )
    except Exception as e:
        logger.error(
            "Document upload error",
            component="EnrichmentRoutes",
            operation="upload_document_error",
            business_id=business_id,
            error_type=type(e).__name__,
            error_message=str(e)[:200]
        )
        raise HTTPException(
            status_code=400,
            detail={
                "code": "UPLOAD_FAILED",
                "message": str(e)
            }
        )
