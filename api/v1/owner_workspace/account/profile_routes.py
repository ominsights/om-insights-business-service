"""Business-owner profile routes.

Only current-owner business profile reads/writes belong here. Platform operator
business management lives under `api/v1/platform_admin`.
"""

from fastapi import APIRouter, Depends
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.owner_workspace.dependencies import (
    BusinessOwnerContext,
    get_business_owner,
    get_profile_service,
)
from exceptions import BusinessNotFoundException
from models.business_profile.profile import UpdateBusinessRequest
from services.business_profile.profile_service import ProfileService

logger = StructuredLogger.get_logger("business-service")
router = APIRouter(prefix="/businesses", tags=["business-profile"])


@router.get(
    "/me",
    summary="Get my business",
    description="Get the current user's business profile.",
)
@api_handler()
async def get_my_business(
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: ProfileService = Depends(get_profile_service),
):
    """Get the authenticated owner's business profile."""
    profile = service.get_owner_profile(owner.business_id, user_id=owner.user_id)
    if not profile:
        raise BusinessNotFoundException(owner.business_id)
    return {
        "success": True,
        "data": profile.model_dump() if hasattr(profile, "model_dump") else profile,
    }


@router.put(
    "/me",
    summary="Update my business",
    description="Update the current user's business profile.",
)
@api_handler()
async def update_my_business(
    request: UpdateBusinessRequest,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: ProfileService = Depends(get_profile_service),
):
    """Update the authenticated owner's business profile."""
    profile = service.update_owner_profile(owner.business_id, request, user_id=owner.user_id)
    if not profile:
        raise BusinessNotFoundException(owner.business_id)
    logger.info("User updated business", user_id=owner.user_id, business_id=owner.business_id)
    return {
        "success": True,
        "data": profile.model_dump() if hasattr(profile, "model_dump") else profile,
    }
