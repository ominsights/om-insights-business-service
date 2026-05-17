"""Owner dashboard attention routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from shared_layer.exceptions import api_handler

from api.v1.auth.dependencies import get_current_user
from api.v1.owner_workspace.dependencies import get_profile_service
from services.business_profile.profile_service import ProfileService
from services.verticals.dispatch.attention import collect_vertical_attention

router = APIRouter(prefix="/businesses", tags=["dashboard"])


@router.get("/me/attention", summary="List dashboard attention items")
@api_handler()
async def list_my_attention(
    limit: int = Query(default=5, ge=1, le=10),
    current_user: dict = Depends(get_current_user),
    profile_service: ProfileService = Depends(get_profile_service),
):
    """Return vertical-neutral alert records for the owner dashboard."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    profile = profile_service.get_profile(business_id)
    if not profile:
        raise HTTPException(
            status_code=404,
            detail={"code": "NO_BUSINESS", "message": "Business not found"},
        )

    alerts = collect_vertical_attention(
        _profile_value(profile, "domain"),
        business_id,
        limit=limit,
    )
    return {"success": True, "data": {"alerts": alerts}}


def _profile_value(profile: Any, key: str) -> Any:
    if isinstance(profile, dict):
        return profile.get(key)
    return getattr(profile, key, None)
