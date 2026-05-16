"""Platform-admin business management routes.

Mounted under `/v1/admin/businesses*` for the internal OmInsights admin shell.
Business-owner workspace routes belong under `api/v1/user/*`.
"""

from typing import Optional

from fastapi import APIRouter, Depends
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.auth.dependencies import get_current_admin
from api.v1.platform_admin.dependencies import get_platform_admin_business_service
from exceptions import BusinessNotFoundException, InvalidStatusTransitionException
from models.business.admin import BusinessStatsResponse
from models.business.profile import UpdateBusinessRequest
from models.business.status import ChangeStatusRequest
from models.tools.config import ToolConfigRequest
from services.platform_admin.platform_admin_service import PlatformAdminBusinessService

logger = StructuredLogger.get_logger("business-service")

router = APIRouter(prefix="/admin/businesses", tags=["platform-admin-businesses"])


@router.get("", summary="List all businesses (Platform admin)")
@api_handler()
async def list_all_businesses(
    page: int = 1,
    page_size: int = 20,
    status: Optional[str] = None,
    domain: Optional[str] = None,
    city: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "created_at",
    sort_order: str = "desc",
    current_admin: dict = Depends(get_current_admin),
    service: PlatformAdminBusinessService = Depends(
        get_platform_admin_business_service
    ),
):
    """List tenant businesses for OmInsights operators."""
    result = service.list_businesses(
        status=status,
        domain=domain,
        city=city,
        search=search,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    logger.info(
        "Platform admin listed businesses",
        admin_id=current_admin["sub"],
        total=result["total"],
    )
    return {"success": True, "data": result}


@router.get(
    "/stats",
    response_model=BusinessStatsResponse,
    summary="Get platform business statistics",
)
@api_handler()
async def get_platform_stats(
    current_admin: dict = Depends(get_current_admin),
    service: PlatformAdminBusinessService = Depends(
        get_platform_admin_business_service
    ),
):
    """Return aggregate business statistics for the admin dashboard."""
    stats = service.get_statistics()
    logger.info("Platform admin retrieved stats", admin_id=current_admin["sub"])
    return stats


@router.post("/bulk/status", summary="Bulk status update (Platform admin)")
@api_handler()
async def bulk_status_update(
    business_ids: list[str],
    new_status: str,
    reason: Optional[str] = None,
    current_admin: dict = Depends(get_current_admin),
    service: PlatformAdminBusinessService = Depends(
        get_platform_admin_business_service
    ),
):
    """Update status for multiple tenant businesses at once."""
    results = service.bulk_change_status(
        business_ids=business_ids, new_status=new_status, reason=reason
    )
    logger.info(
        "Platform admin bulk status update",
        admin_id=current_admin["sub"],
        success_count=len(results["success"]),
        failed_count=len(results["failed"]),
    )
    return {"success": True, "data": results}


@router.get("/{business_id}", summary="Get business by ID (Platform admin)")
@api_handler()
async def get_business(
    business_id: str,
    current_admin: dict = Depends(get_current_admin),
    service: PlatformAdminBusinessService = Depends(
        get_platform_admin_business_service
    ),
):
    """Return one tenant business profile for internal support/admin views."""
    del current_admin
    business = service.get_business(business_id)
    if not business:
        raise BusinessNotFoundException(business_id)
    return {
        "success": True,
        "data": business.model_dump() if hasattr(business, "model_dump") else business,
    }


@router.put("/{business_id}", summary="Update business by ID (Platform admin)")
@api_handler()
async def update_business(
    business_id: str,
    request: UpdateBusinessRequest,
    current_admin: dict = Depends(get_current_admin),
    service: PlatformAdminBusinessService = Depends(
        get_platform_admin_business_service
    ),
):
    """Update one tenant business profile from the admin shell."""
    business = service.update_business(business_id, request)
    if not business:
        raise BusinessNotFoundException(business_id)
    logger.info(
        "Platform admin updated business",
        admin_id=current_admin["sub"],
        business_id=business_id,
    )
    return {
        "success": True,
        "data": business.model_dump() if hasattr(business, "model_dump") else business,
    }


@router.post("/{business_id}/status", summary="Update business status (Platform admin)")
@api_handler()
async def admin_change_status(
    business_id: str,
    request: ChangeStatusRequest,
    current_admin: dict = Depends(get_current_admin),
    service: PlatformAdminBusinessService = Depends(
        get_platform_admin_business_service
    ),
):
    """Change tenant business status as an OmInsights operator."""
    try:
        response = service.change_status(business_id, request)
        if not response:
            raise BusinessNotFoundException(business_id)
        logger.info(
            "Platform admin changed business status",
            admin_id=current_admin["sub"],
            business_id=business_id,
            new_status=response.new_status.value,
        )
        return {
            "success": True,
            "data": (
                response.model_dump() if hasattr(response, "model_dump") else response
            ),
        }
    except ValueError as exc:
        error_msg = str(exc)
        current_status = (
            error_msg.split(": ")[1].split(" →")[0] if ": " in error_msg else "unknown"
        )
        raise InvalidStatusTransitionException(
            business_id=business_id,
            current_status=current_status,
            requested_status=request.new_status.value,
        )


@router.get("/{business_id}/tools", summary="Get business tools (Platform admin)")
@api_handler()
async def get_business_tools(
    business_id: str,
    current_admin: dict = Depends(get_current_admin),
    service: PlatformAdminBusinessService = Depends(
        get_platform_admin_business_service
    ),
):
    """Return tool configuration for one tenant business."""
    del current_admin
    tools = service.get_tools(business_id)
    if not tools:
        raise BusinessNotFoundException(business_id)
    return {
        "success": True,
        "data": tools.model_dump() if hasattr(tools, "model_dump") else tools,
    }


@router.post("/{business_id}/tools", summary="Update business tools (Platform admin)")
@api_handler()
async def update_business_tools(
    business_id: str,
    request: ToolConfigRequest,
    current_admin: dict = Depends(get_current_admin),
    service: PlatformAdminBusinessService = Depends(
        get_platform_admin_business_service
    ),
):
    """Update tool configuration for one tenant business."""
    tools = service.update_tools(business_id, request)
    if not tools:
        raise BusinessNotFoundException(business_id)
    logger.info(
        "Platform admin updated business tools",
        admin_id=current_admin["sub"],
        business_id=business_id,
    )
    return {
        "success": True,
        "data": tools.model_dump() if hasattr(tools, "model_dump") else tools,
    }


@router.delete("/{business_id}", summary="Delete business (Platform admin)")
@api_handler()
async def delete_business(
    business_id: str,
    current_admin: dict = Depends(get_current_admin),
    service: PlatformAdminBusinessService = Depends(
        get_platform_admin_business_service
    ),
):
    """Soft-delete one tenant business and unlink users still attached to it."""
    if not service.delete_business(business_id):
        raise BusinessNotFoundException(business_id)
    logger.info(
        "Platform admin deleted business",
        admin_id=current_admin["sub"],
        business_id=business_id,
    )
    return {"success": True, "message": f"Business {business_id} has been deleted"}
