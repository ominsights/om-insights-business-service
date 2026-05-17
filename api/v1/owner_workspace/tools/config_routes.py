"""Business-owner legacy tool configuration routes.

These endpoints manage per-business enabled/disabled tool configuration. The
catalog read surface is separate in `tool_catalog_routes.py`.
"""

from fastapi import APIRouter, Depends
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.owner_workspace.dependencies import (
    BusinessOwnerContext,
    get_business_owner,
    get_tool_config_service,
)
from exceptions import BusinessNotFoundException
from models.tools.config import ToolConfigRequest
from services.tools.tool_config_service import ToolConfigService

logger = StructuredLogger.get_logger("business-service")
router = APIRouter(prefix="/businesses", tags=["business-tool-config"])


@router.get(
    "/me/tools",
    summary="Get my tools",
    description="Get tool configuration for current user's business.",
)
@api_handler()
async def get_my_tools(
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: ToolConfigService = Depends(get_tool_config_service),
):
    """Get tool configuration for the authenticated owner's business."""
    tools = service.get_tools(owner.business_id)
    if not tools:
        raise BusinessNotFoundException(owner.business_id)
    return {
        "success": True,
        "data": tools.model_dump() if hasattr(tools, "model_dump") else tools,
    }


@router.post(
    "/me/tools",
    summary="Update my tools",
    description="Update tool configuration for current user's business.",
)
@api_handler()
async def update_my_tools(
    request: ToolConfigRequest,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: ToolConfigService = Depends(get_tool_config_service),
):
    """Update tool configuration for the authenticated owner's business."""
    tools = service.update_tools(owner.business_id, request)
    if not tools:
        raise BusinessNotFoundException(owner.business_id)
    logger.info("User updated tools", user_id=owner.user_id, business_id=owner.business_id)
    return {
        "success": True,
        "data": tools.model_dump() if hasattr(tools, "model_dump") else tools,
    }
