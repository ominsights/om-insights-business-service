"""Business-owner storage usage routes."""

from fastapi import APIRouter, Depends, HTTPException
from shared_layer.exceptions import api_handler

from api.v1.auth.dependencies import get_current_user
from api.v1.owner_workspace.dependencies import get_document_service
from services.documents.document_service import DocumentService

router = APIRouter(prefix="/businesses", tags=["business-storage"])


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
                "message": "You need to register a business first",
            },
        )
    return {"success": True, "data": service.get_storage_usage(business_id)}
