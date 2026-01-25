"""
Admin API Routes.

Admin-only endpoints for:
- Managing all businesses
- Managing users
- Platform statistics
- Bulk operations

Uses shared_layer for logging and exception handling.
"""

import sys
sys.path.insert(0, '..')

from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, status

from models.requests import (
    ChangeStatusRequest,
    ChangeStatusResponse,
    ListBusinessesResponse,
    BusinessStatsResponse,
)
from services.profile_service import ProfileService
from services.status_service import StatusService
from api.dependencies import get_profile_service, get_status_service
from api.v1.auth.dependencies import get_current_admin, get_auth_container
from shared_layer.logging import StructuredLogger
from shared_layer.exceptions import api_handler
from exceptions import BusinessNotFoundException, InvalidStatusTransitionException

logger = StructuredLogger.get_logger("business-service")

router = APIRouter(prefix="/admin", tags=["admin"])


# ═══════════════════════════════════════════════════════════════════════════════
# BUSINESS MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/businesses",
    response_model=ListBusinessesResponse,
    summary="List all businesses (Admin)",
    description="Get paginated list of all businesses with filters.",
)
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
    service: ProfileService = Depends(get_profile_service),
):
    """List all businesses with admin access."""
    page_size = min(page_size, 100)
    page = max(page, 1)
    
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
        "Admin listed businesses",
        admin_id=current_admin["sub"],
        total=result["total"],
    )
    
    return result


@router.get(
    "/businesses/stats",
    response_model=BusinessStatsResponse,
    summary="Get platform statistics (Admin)",
    description="Get aggregate statistics for admin dashboard.",
)
@api_handler()
async def get_platform_stats(
    current_admin: dict = Depends(get_current_admin),
    service: ProfileService = Depends(get_profile_service),
):
    """Get platform-wide statistics."""
    stats = service.get_statistics()
    
    logger.info("Admin retrieved stats", admin_id=current_admin["sub"])
    
    return stats


@router.post(
    "/businesses/{business_id}/status",
    response_model=ChangeStatusResponse,
    summary="Update business status (Admin)",
    description="Change business status (approve, suspend, etc.).",
)
@api_handler()
async def admin_change_status(
    business_id: str,
    request: ChangeStatusRequest,
    current_admin: dict = Depends(get_current_admin),
    service: StatusService = Depends(get_status_service),
):
    """Change business status as admin."""
    try:
        response = service.change_status(business_id, request)
        
        if not response:
            raise BusinessNotFoundException(business_id)
        
        logger.info(
            "Admin changed business status",
            admin_id=current_admin["sub"],
            business_id=business_id,
            new_status=response.new_status.value,
        )
        
        return response
        
    except ValueError as e:
        error_msg = str(e)
        current_status = error_msg.split(": ")[1].split(" →")[0] if ": " in error_msg else "unknown"
        raise InvalidStatusTransitionException(
            business_id=business_id,
            current_status=current_status,
            requested_status=request.new_status.value,
        )


# ═══════════════════════════════════════════════════════════════════════════════
# USER MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/users",
    summary="List all users (Admin)",
    description="Get paginated list of all users with filters.",
)
@api_handler()
async def list_all_users(
    page: int = 1,
    page_size: int = 20,
    role: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    current_admin: dict = Depends(get_current_admin),
):
    """List all users with admin access."""
    container = get_auth_container()
    user_repo = container.user_repo
    
    page_size = min(page_size, 100)
    page = max(page, 1)
    
    users, total = user_repo.list_users(
        role=role,
        status=status,
        search=search,
        page=page,
        page_size=page_size,
    )
    
    # Convert to response format
    items = []
    for doc in users:
        items.append({
            "user_id": doc.get("_id") or doc.get("user_id"),
            "email": doc.get("email"),
            "name": doc.get("name"),
            "phone": doc.get("phone"),
            "role": doc.get("role"),
            "status": doc.get("status"),
            "business_id": doc.get("business_id"),
            "is_verified": doc.get("is_verified", False),
            "created_at": doc.get("created_at"),
            "last_login": doc.get("last_login"),
        })
    
    total_pages = (total + page_size - 1) // page_size
    
    logger.info(
        "Admin listed users",
        admin_id=current_admin["sub"],
        total=total,
    )
    
    return {
        "success": True,
        "data": {
            "users": items,
            "pagination": {
                "page": page,
                "limit": page_size,
                "total": total,
                "total_pages": total_pages,
            }
        }
    }


@router.post(
    "/users/{user_id}/suspend",
    summary="Suspend user (Admin)",
    description="Suspend a user account.",
)
@api_handler()
async def suspend_user(
    user_id: str,
    current_admin: dict = Depends(get_current_admin),
):
    """Suspend a user account."""
    container = get_auth_container()
    user_repo = container.user_repo
    
    user = user_repo.suspend_user(user_id)
    
    if not user:
        raise HTTPException(
            status_code=404,
            detail={"code": "USER_NOT_FOUND", "message": "User not found"}
        )
    
    logger.info(
        "Admin suspended user",
        admin_id=current_admin["sub"],
        user_id=user_id,
    )
    
    return {
        "success": True,
        "message": f"User {user_id} has been suspended"
    }


# ═══════════════════════════════════════════════════════════════════════════════
# BULK OPERATIONS
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/businesses/bulk/status",
    summary="Bulk status update (Admin)",
    description="Update status for multiple businesses at once.",
)
@api_handler()
async def bulk_status_update(
    business_ids: list[str],
    new_status: str,
    reason: Optional[str] = None,
    current_admin: dict = Depends(get_current_admin),
    service: StatusService = Depends(get_status_service),
):
    """Bulk update business status."""
    from models.business import BusinessStatus
    
    results = {
        "success": [],
        "failed": []
    }
    
    for business_id in business_ids:
        try:
            request = ChangeStatusRequest(
                new_status=BusinessStatus(new_status),
                reason=reason
            )
            response = service.change_status(business_id, request)
            
            if response:
                results["success"].append(business_id)
            else:
                results["failed"].append({
                    "business_id": business_id,
                    "error": "Business not found"
                })
        except Exception as e:
            results["failed"].append({
                "business_id": business_id,
                "error": str(e)
            })
    
    logger.info(
        "Admin bulk status update",
        admin_id=current_admin["sub"],
        success_count=len(results["success"]),
        failed_count=len(results["failed"]),
    )
    
    return {
        "success": True,
        "data": results
    }


@router.delete(
    "/businesses/{business_id}",
    summary="Delete business (Admin)",
    description="Permanently delete a business. Use with caution!",
)
@api_handler()
async def delete_business(
    business_id: str,
    current_admin: dict = Depends(get_current_admin),
    service: ProfileService = Depends(get_profile_service),
):
    """Delete a business permanently."""
    from api.dependencies import get_container
    
    container = get_container()
    
    # Get business first to find owner
    business = service.get_profile(business_id)
    if not business:
        raise BusinessNotFoundException(business_id)
    
    # Delete from businesses collection
    deleted = container.mongodb.delete_one("businesses", {"business_id": business_id})
    
    if not deleted:
        raise BusinessNotFoundException(business_id)
    
    # Also unlink from user if owner exists
    owner_user_id = getattr(business, 'owner_user_id', None)
    if owner_user_id:
        container.mongodb.update_one("users", {"user_id": owner_user_id}, {"business_id": None})
    
    # Delete related data using db directly for delete_many
    container.mongodb.db["phone_mappings"].delete_many({"business_id": business_id})
    container.mongodb.db["verifications"].delete_many({"business_id": business_id})
    container.mongodb.db["enrichments"].delete_many({"business_id": business_id})
    
    logger.info(
        "Admin deleted business",
        admin_id=current_admin["sub"],
        business_id=business_id,
    )
    
    return {
        "success": True,
        "message": f"Business {business_id} has been deleted"
    }
