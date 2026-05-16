"""Business-owner tool request routes.

Tool requests are the owner feedback loop for requesting, discovering, and
upvoting future tools. Published custom-tool CRUD lives in custom-tool modules.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.user.dependencies import (
    BusinessOwnerContext,
    get_business_owner,
    get_tool_request_service,
)
from services.tools.tool_request_service import (
    CreateToolRequestInput,
    ToolRequestListResponse,
    ToolRequestService,
)

logger = StructuredLogger.get_logger("business-service")
router = APIRouter(prefix="/businesses", tags=["business-tool-requests"])


@router.post(
    "/me/tool-requests",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    summary="Submit tool request",
    description="Submit a request for a new tool. This helps us understand what tools you need.",
)
@api_handler()
async def create_tool_request(
    request: CreateToolRequestInput,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """Submit a tool request for the authenticated owner's business."""
    try:
        result = service.create_request(
            user_id=owner.user_id, business_id=owner.business_id, input_data=request
        )
        logger.info(
            "Tool request submitted",
            user_id=owner.user_id,
            business_id=owner.business_id,
            request_id=result.request_id,
        )
        return {
            "success": True,
            "message": "Tool request submitted successfully. We'll review it soon!",
            "data": result.model_dump(),
        }
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail={"code": "INVALID_REQUEST", "message": str(exc)}
        )


@router.get(
    "/me/tool-requests",
    response_model=ToolRequestListResponse,
    summary="List my tool requests",
    description="Get all tool requests submitted by your business.",
)
@api_handler()
async def list_my_tool_requests(
    status_filter: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """List tool requests for the authenticated owner's business."""
    return service.list_my_requests(
        business_id=owner.business_id,
        status=status_filter,
        page=page,
        page_size=min(page_size, 50),
    )


@router.get(
    "/me/tool-requests/{request_id}",
    summary="Get tool request",
    description="Get details of a specific tool request.",
)
@api_handler()
async def get_tool_request(
    request_id: str,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """Get one tool request owned by the current business."""
    result = service.get_request(request_id, owner.business_id)
    if not result:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Tool request not found"},
        )
    return {"success": True, "data": result.model_dump()}


@router.delete(
    "/me/tool-requests/{request_id}",
    summary="Delete tool request",
    description="Delete a pending tool request owned by the current business.",
)
@api_handler()
async def delete_tool_request(
    request_id: str,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """Delete a pending tool request owned by the current business."""
    try:
        deleted = service.delete_request(request_id, owner.business_id)
        if not deleted:
            raise HTTPException(
                status_code=404,
                detail={"code": "NOT_FOUND", "message": "Tool request not found"},
            )
        return {"success": True, "message": "Tool request deleted"}
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail={"code": "INVALID_OPERATION", "message": str(exc)}
        )


@router.get(
    "/tool-requests/discover",
    response_model=ToolRequestListResponse,
    summary="Discover tool requests",
    description="See tool requests from other businesses. Upvote ones you want too!",
)
@api_handler()
async def discover_tool_requests(
    page: int = 1,
    page_size: int = 20,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """Discover other businesses' pending tool requests."""
    return service.list_all_requests(
        current_business_id=owner.business_id, page=page, page_size=min(page_size, 50)
    )


@router.post(
    "/tool-requests/{request_id}/upvote",
    summary="Upvote tool request",
    description="Upvote a tool request to help prioritize it.",
)
@api_handler()
async def upvote_tool_request(
    request_id: str,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """Upvote a tool request as the current business."""
    try:
        result = service.upvote_request(request_id, owner.business_id)
        if not result:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "ALREADY_UPVOTED",
                    "message": "You've already upvoted this request",
                },
            )
        return {
            "success": True,
            "message": "Upvote added!",
            "data": result.model_dump(),
        }
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail={"code": "INVALID_OPERATION", "message": str(exc)}
        )


@router.delete(
    "/tool-requests/{request_id}/upvote",
    summary="Remove upvote",
    description="Remove your upvote from a tool request.",
)
@api_handler()
async def remove_upvote(
    request_id: str,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: ToolRequestService = Depends(get_tool_request_service),
):
    """Remove the current business's upvote from a tool request."""
    result = service.remove_upvote(request_id, owner.business_id)
    if not result:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "NOT_UPVOTED",
                "message": "You haven't upvoted this request",
            },
        )
    return {"success": True, "message": "Upvote removed", "data": result.model_dump()}
