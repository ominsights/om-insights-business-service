"""Custom-tool draft routes for business owners.

Drafts are editable authoring records. They do not enter the MCP runtime catalog
until the publish endpoint validates and compiles them through
`CustomToolService`.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from shared_layer.exceptions import api_handler

from api.v1.auth.dependencies import get_current_user
from api.v1.billing.dependencies import (
    BusinessModeScope,
    check_entitlement,
    get_entitlement_service,
    get_resource_counter_service,
    record_entitled_usage,
)
from api.v1.user.dependencies import get_custom_tool_service, get_profile_service
from api.v1.user.tools.authoring import ensure_custom_tool_authoring_enabled
from models.business_mode.enums import ActionKey
from models.tools.custom_tools import (
    CreateCustomToolDraftRequest,
    UpdateCustomToolDraftRequest,
)
from services.business_profile.profile_service import ProfileService
from services.tools.custom_tool_service import CustomToolService, CustomToolValidationError

router = APIRouter(prefix="/businesses", tags=["business-custom-tool-drafts"])
_ensure_custom_tool_authoring_enabled = ensure_custom_tool_authoring_enabled


@router.get(
    "/me/custom-tool-drafts",
    summary="List custom tool drafts",
    description="List editable custom tool drafts for the current business.",
)
@api_handler()
async def list_custom_tool_drafts(
    current_user: dict = Depends(get_current_user),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """List custom tool drafts for this business."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    drafts = service.list_drafts(business_id)
    return {"success": True, "data": drafts, "total": len(drafts)}


@router.post(
    "/me/custom-tool-drafts",
    status_code=status.HTTP_201_CREATED,
    summary="Create custom tool draft",
    description="Create an editable custom tool draft. Drafts do not enter the MCP catalog until published.",
)
@api_handler()
async def create_custom_tool_draft(
    request: CreateCustomToolDraftRequest,
    current_user: dict = Depends(get_current_user),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """Create a custom tool draft."""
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

    _ensure_custom_tool_authoring_enabled("create_custom_tool_draft", current_user)
    result = service.create_draft(
        business_id=business_id,
        user_id=user_id,
        payload=request.payload.model_dump(exclude_none=True),
        source_tool_id=request.source_tool_id,
    )
    return {"success": True, "message": "Draft saved", "data": result}


@router.get(
    "/me/custom-tool-drafts/{draft_id}",
    summary="Get custom tool draft",
    description="Get a specific custom tool draft.",
)
@api_handler()
async def get_custom_tool_draft(
    draft_id: str,
    current_user: dict = Depends(get_current_user),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """Get a custom tool draft."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )
    draft = service.get_draft(draft_id, business_id)
    if not draft:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Custom tool draft not found"},
        )
    return {"success": True, "data": draft}


@router.put(
    "/me/custom-tool-drafts/{draft_id}",
    summary="Update custom tool draft",
    description="Update a custom tool draft and return validation status.",
)
@api_handler()
async def update_custom_tool_draft(
    draft_id: str,
    request: UpdateCustomToolDraftRequest,
    current_user: dict = Depends(get_current_user),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """Update a custom tool draft."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )
    _ensure_custom_tool_authoring_enabled("update_custom_tool_draft", current_user)
    draft = service.update_draft(
        draft_id, business_id, request.payload.model_dump(exclude_none=True)
    )
    if not draft:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Custom tool draft not found"},
        )
    return {"success": True, "message": "Draft saved", "data": draft}


@router.post(
    "/me/custom-tool-drafts/{draft_id}/validate",
    summary="Validate custom tool draft",
    description="Run the custom tool quality gate without publishing.",
)
@api_handler()
async def validate_custom_tool_draft(
    draft_id: str,
    current_user: dict = Depends(get_current_user),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """Validate a custom tool draft."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )
    validation = service.validate_draft(draft_id, business_id)
    if validation is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Custom tool draft not found"},
        )
    return {"success": True, "data": validation}


@router.post(
    "/me/custom-tool-drafts/{draft_id}/publish",
    status_code=status.HTTP_201_CREATED,
    summary="Publish custom tool draft",
    description="Validate, compile, and publish a custom tool draft into the MCP catalog.",
)
@api_handler()
async def publish_custom_tool_draft(
    draft_id: str,
    current_user: dict = Depends(get_current_user),
    profile_service: ProfileService = Depends(get_profile_service),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """Publish a custom tool draft."""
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
    _ensure_custom_tool_authoring_enabled("publish_custom_tool_draft", current_user)
    business_mode_scope = BusinessModeScope.from_user(
        current_user, business_id=business_id
    )
    check_entitlement(
        action_key=ActionKey.PUBLISH_CUSTOM_TOOL.value, scope=business_mode_scope
    )
    business = profile_service.get_profile(business_id)
    vertical = getattr(business, "domain", "all") if business else "all"
    plan_code, _, _, _ = get_entitlement_service().resolve_effective_plan(
        business_id,
        user_id=business_mode_scope.user_id,
        legacy_plan=getattr(business, "plan", None) if business else None,
    )
    business_plan = plan_code.value
    try:
        result = service.publish_draft(
            draft_id, business_id, user_id, vertical, business_plan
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
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_CUSTOM_TOOL_DRAFT", "message": str(e)},
        )
    get_resource_counter_service().record_delta(
        business_id=business_id,
        resource="custom_tools",
        delta=1,
        source="custom_tool_draft_publish",
        idempotency_key=f"custom_tool_draft_publish:{business_id}:{draft_id}",
        metadata={"draft_id": draft_id, "tool_id": result.get("tool_id")},
    )
    record_entitled_usage(
        action_key=ActionKey.PUBLISH_CUSTOM_TOOL.value, scope=business_mode_scope
    )
    return {"success": True, "message": "Tool published successfully!", "data": result}


@router.delete(
    "/me/custom-tool-drafts/{draft_id}",
    summary="Delete custom tool draft",
    description="Delete an unpublished custom tool draft.",
)
@api_handler()
async def delete_custom_tool_draft(
    draft_id: str,
    current_user: dict = Depends(get_current_user),
    service: CustomToolService = Depends(get_custom_tool_service),
):
    """Delete a custom tool draft."""
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )
    _ensure_custom_tool_authoring_enabled("delete_custom_tool_draft", current_user)
    deleted = service.delete_draft(draft_id, business_id)
    if not deleted:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Custom tool draft not found"},
        )
    return {"success": True, "message": "Draft deleted"}
