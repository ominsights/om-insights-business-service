"""Published custom-tool routes for business owners.

Draft authoring lives in `custom_tool_draft_routes.py`. This module is only the
published MCP-tool control plane: create, list, get, update, delete, and toggle.
Entitlement checks remain explicit until the shared guard dependency can carry
post-success usage metadata.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.auth.dependencies import get_current_user
from api.v1.billing.dependencies import (
    BusinessModeScope,
    check_entitlement,
    get_entitlement_service,
    get_plan_service,
    get_resource_counter_service,
    record_entitled_usage,
)
from api.v1.user.dependencies import get_custom_tool_service, get_profile_service
from api.v1.user.tools.authoring import ensure_custom_tool_authoring_enabled
from config.settings import get_settings
from models.business_mode.enums import ActionKey
from models.tools.custom_tools import CreateCustomToolRequest, UpdateCustomToolRequest
from services.business_profile.profile_service import ProfileService
from services.common.plan_tiers import mcp_tier_for_plan
from services.tools.custom_tool_service import CustomToolService, CustomToolValidationError

logger = StructuredLogger.get_logger("business-service")
router = APIRouter(prefix="/businesses", tags=["business-custom-tools"])
_ensure_custom_tool_authoring_enabled = ensure_custom_tool_authoring_enabled


@router.post(
    "/me/custom-tools",
    status_code=status.HTTP_201_CREATED,
    summary="Create custom tool",
    description="Create a custom AI tool for your business. Uses the same schema as system tools.",
)
@api_handler()
async def create_custom_tool(
    request: CreateCustomToolRequest,
    current_user: dict = Depends(get_current_user),
    profile_service: ProfileService = Depends(get_profile_service),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """Create a custom AI tool."""
    business_id = current_user.get("business_id")
    user_id = current_user.get("sub")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    _ensure_custom_tool_authoring_enabled("create_custom_tool", current_user)
    business_mode_scope = BusinessModeScope.from_user(
        current_user, business_id=business_id
    )
    check_entitlement(
        action_key=ActionKey.PUBLISH_CUSTOM_TOOL.value, scope=business_mode_scope
    )

    # Get business domain for vertical scoping
    business = profile_service.get_profile(business_id)
    vertical = getattr(business, "domain", "all") if business else "all"
    plan_code, _, _, _ = get_entitlement_service().resolve_effective_plan(
        business_id,
        user_id=business_mode_scope.user_id,
        legacy_plan=getattr(business, "plan", None) if business else None,
    )
    business_plan = plan_code.value

    try:
        result = service.create_tool(
            business_id=business_id,
            user_id=user_id,
            vertical=vertical,
            data=request.model_dump(),
            business_plan=business_plan,
        )
    except CustomToolValidationError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "CUSTOM_TOOL_VALIDATION_FAILED",
                "message": str(e),
                "validation": e.validation.model_dump(),
            },
        )

    logger.info(
        "Custom tool created",
        user_id=user_id,
        business_id=business_id,
        tool_id=result.get("tool_id"),
    )
    get_resource_counter_service().record_delta(
        business_id=business_id,
        resource="custom_tools",
        delta=1,
        source="custom_tool_create",
        idempotency_key=f"custom_tool_create:{business_id}:{result.get('tool_id')}",
        metadata={"tool_id": result.get("tool_id")},
    )
    record_entitled_usage(
        action_key=ActionKey.PUBLISH_CUSTOM_TOOL.value, scope=business_mode_scope
    )

    return {"success": True, "message": "Tool created successfully!", "data": result}


@router.get(
    "/me/custom-tools",
    summary="List my custom tools",
    description="Get all custom tools created by your business.",
)
@api_handler()
async def list_custom_tools(
    current_user: dict = Depends(get_current_user),
    profile_service: ProfileService = Depends(get_profile_service),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """List all custom tools for this business."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    tools = service.list_tools(business_id)
    business = profile_service.get_profile(business_id)
    business_mode_scope = BusinessModeScope.from_user(
        current_user, business_id=business_id
    )
    plan_code, _, _, _ = get_entitlement_service().resolve_effective_plan(
        business_id,
        user_id=business_mode_scope.user_id,
        legacy_plan=getattr(business, "plan", None) if business else None,
    )
    business_plan = plan_code.value
    limit_value = get_plan_service().get_limit(business_plan, "custom_tools")
    limit = None if limit_value == -1 else int(limit_value or 0)
    total = len(tools)
    return {
        "success": True,
        "data": tools,
        "total": total,
        "limit": limit,
        "remaining": None if limit is None else max(limit - total, 0),
        "authoring_enabled": get_settings().is_custom_tool_authoring_enabled,
        "business_tier": mcp_tier_for_plan(business_plan),
    }


@router.get(
    "/me/custom-tools/{tool_id}",
    summary="Get custom tool",
    description="Get details of a specific custom tool.",
)
@api_handler()
async def get_custom_tool(
    tool_id: str,
    current_user: dict = Depends(get_current_user),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """Get a specific custom tool."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    tool = service.get_tool(tool_id, business_id)

    if not tool:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Custom tool not found"},
        )

    return {"success": True, "data": tool}


@router.put(
    "/me/custom-tools/{tool_id}",
    summary="Update custom tool",
    description="Update a custom AI tool. Only provided fields are updated.",
)
@api_handler()
async def update_custom_tool(
    tool_id: str,
    request: UpdateCustomToolRequest,
    current_user: dict = Depends(get_current_user),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """Update a custom tool."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    _ensure_custom_tool_authoring_enabled("update_custom_tool", current_user)

    # Only send non-None fields
    update_data = request.model_dump(exclude_none=True)

    if not update_data:
        raise HTTPException(
            status_code=400,
            detail={"code": "EMPTY_UPDATE", "message": "No fields to update"},
        )

    try:
        result = service.update_tool(tool_id, business_id, update_data)
    except CustomToolValidationError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "CUSTOM_TOOL_VALIDATION_FAILED",
                "message": str(e),
                "validation": e.validation.model_dump(),
            },
        )

    if not result:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NOT_FOUND",
                "message": "Custom tool not found or not owned by your business",
            },
        )

    logger.info(
        "Custom tool updated",
        user_id=current_user.get("sub"),
        business_id=business_id,
        tool_id=tool_id,
    )

    return {"success": True, "message": "Tool updated successfully!", "data": result}


@router.delete(
    "/me/custom-tools/{tool_id}",
    summary="Delete custom tool",
    description="Delete a custom AI tool (only your own business tools).",
)
@api_handler()
async def delete_custom_tool(
    tool_id: str,
    current_user: dict = Depends(get_current_user),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """Delete a custom tool."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    _ensure_custom_tool_authoring_enabled("delete_custom_tool", current_user)

    deleted = service.delete_tool(tool_id, business_id)

    if not deleted:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NOT_FOUND",
                "message": "Custom tool not found or not owned by your business",
            },
        )

    logger.info(
        "Custom tool deleted",
        user_id=current_user.get("sub"),
        business_id=business_id,
        tool_id=tool_id,
    )
    get_resource_counter_service().record_delta(
        business_id=business_id,
        resource="custom_tools",
        delta=-1,
        source="custom_tool_delete",
        idempotency_key=f"custom_tool_delete:{business_id}:{tool_id}",
        metadata={"tool_id": tool_id},
    )

    return {"success": True, "message": "Tool deleted"}


@router.post(
    "/me/custom-tools/{tool_id}/toggle",
    summary="Toggle custom tool",
    description="Enable or disable a custom tool. Only enabled tools appear in Ask AI.",
)
@api_handler()
async def toggle_custom_tool(
    tool_id: str,
    current_user: dict = Depends(get_current_user),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """Toggle a custom tool's enabled state."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    _ensure_custom_tool_authoring_enabled("toggle_custom_tool", current_user)

    current_tool = service.get_tool(tool_id, business_id)
    if not current_tool:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "Tool not found"}
        )
    allow_plan_disabled_enable = False
    if not current_tool.get("enabled") and current_tool.get("disabled_by_plan"):
        snapshot = get_entitlement_service().get_snapshot(
            business_id=business_id,
            user_id=current_user.get("sub"),
        )
        custom_tools = snapshot.usage.get("custom_tools")
        if custom_tools and (
            custom_tools.limit == -1 or custom_tools.used < custom_tools.limit
        ):
            allow_plan_disabled_enable = True
        else:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "CUSTOM_TOOL_PLAN_DISABLED",
                    "message": (
                        "This custom tool is disabled by your current plan. "
                        "Delete other custom tools or upgrade to enable it."
                    ),
                },
            )

    try:
        result = service.toggle_tool(
            tool_id, business_id, allow_plan_disabled_enable=allow_plan_disabled_enable
        )
    except PermissionError as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "CUSTOM_TOOL_PLAN_DISABLED", "message": str(e)},
        )
    except CustomToolValidationError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "CUSTOM_TOOL_VALIDATION_FAILED",
                "message": str(e),
                "validation": e.validation.model_dump(),
            },
        )

    if not result:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "Tool not found"}
        )

    status_msg = "enabled" if result.get("enabled") else "disabled"

    return {"success": True, "message": f"Tool {status_msg}!", "data": result}
