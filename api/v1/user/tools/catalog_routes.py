"""Business-owner tool catalog routes.

This is the read-only catalog surface for available system tools and categories.
Custom tool authoring routes live in the custom-tool modules.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from shared_layer.exceptions import api_handler

from api.v1.auth.dependencies import get_current_user
from api.v1.billing.dependencies import BusinessModeScope, get_entitlement_service
from api.v1.user.dependencies import (
    BusinessOwnerContext,
    get_business_owner,
    get_profile_service,
    get_tool_catalog_service,
)
from models.tools.custom_tools import VALID_TOOL_CATEGORIES
from services.business_profile.profile_service import ProfileService
from services.common.plan_tiers import mcp_tier_for_plan
from services.tools.tool_catalog_service import ToolCatalogService

router = APIRouter(prefix="/businesses", tags=["business-tool-catalog"])


@router.get(
    "/tool-categories",
    summary="Get valid tool categories",
    description="Returns category values for custom-tool authoring.",
)
@api_handler()
async def get_tool_categories(
    current_user: dict = Depends(get_current_user),
    tool_catalog_service: ToolCatalogService = Depends(get_tool_catalog_service),
):
    """Return category values visible in the tool catalog, with authoring fallback values."""
    del current_user
    categories = [
        str(category).strip().lower()
        for category in tool_catalog_service.get_categories()
        if str(category).strip()
    ]
    return {"success": True, "data": sorted(set(categories) or VALID_TOOL_CATEGORIES)}


@router.get(
    "/me/tool-catalog",
    summary="Get tool catalog",
    description="Get all available tools for your business based on domain and subscription tier.",
)
@api_handler()
async def get_tool_catalog(
    category: Optional[str] = None,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    profile_service: ProfileService = Depends(get_profile_service),
    tool_catalog_service: ToolCatalogService = Depends(get_tool_catalog_service),
):
    """Get the tier/domain-filtered tool catalog for the authenticated business."""
    business = profile_service.get_profile(owner.business_id)
    if not business:
        raise HTTPException(
            status_code=404,
            detail={"code": "BUSINESS_NOT_FOUND", "message": "Business not found"},
        )

    business_mode_scope = BusinessModeScope.from_user(
        owner.user, business_id=owner.business_id
    )
    plan_code, _, _, _ = get_entitlement_service().resolve_effective_plan(
        owner.business_id,
        user_id=business_mode_scope.user_id,
        legacy_plan=getattr(business, "plan", None),
    )
    data = tool_catalog_service.get_business_catalog(
        business_id=owner.business_id,
        user_tier=mcp_tier_for_plan(plan_code),
        business_domain=getattr(business, "domain", "all"),
        category=category,
    )
    return {"success": True, **data}


@router.get(
    "/me/tool-catalog/{tool_slug}",
    summary="Get tool details",
    description="Get detailed information about a specific tool.",
)
@api_handler()
async def get_tool_details(
    tool_slug: str,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    profile_service: ProfileService = Depends(get_profile_service),
    tool_catalog_service: ToolCatalogService = Depends(get_tool_catalog_service),
):
    """Get one catalog tool with availability metadata."""
    business = profile_service.get_profile(owner.business_id)
    business_mode_scope = BusinessModeScope.from_user(
        owner.user, business_id=owner.business_id
    )
    plan_code, _, _, _ = get_entitlement_service().resolve_effective_plan(
        owner.business_id,
        user_id=business_mode_scope.user_id,
        legacy_plan=getattr(business, "plan", None) if business else None,
    )
    tool = tool_catalog_service.get_business_tool(
        tool_slug=tool_slug,
        business_id=owner.business_id,
        user_tier=mcp_tier_for_plan(plan_code),
        business_domain=getattr(business, "domain", "all") if business else "all",
    )
    if not tool:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "TOOL_NOT_FOUND",
                "message": f"Tool '{tool_slug}' not found",
            },
        )
    return {"success": True, "tool": tool}
