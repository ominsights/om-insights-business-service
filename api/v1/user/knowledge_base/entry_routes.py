"""Business-owner Knowledge Base entry lifecycle routes.

Stats and style-extraction helper endpoints live in
`knowledge_base_utility_routes.py`. This module stays focused on entry CRUD and
enable/disable behavior.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.auth.dependencies import get_current_user
from api.v1.billing.dependencies import (
    BusinessModeScope,
    check_entitlement,
    record_entitled_usage,
)
from api.v1.user.dependencies import get_knowledge_base_service as get_kb_service
from models.business_mode.enums import ActionKey
from models.knowledge_base.schemas import CreateKBEntryRequest, UpdateKBEntryRequest
from services.knowledge_base.knowledge_base_service import KnowledgeBaseService

logger = StructuredLogger.get_logger("business-service")

user_kb_router = APIRouter(prefix="/businesses", tags=["knowledge-base"])


def _business_mode_scope(current_user: dict, business_id: str) -> BusinessModeScope:
    return BusinessModeScope.from_user(current_user, business_id=business_id)


def _kb_entry_is_active(entry: dict | None) -> bool:
    return bool(
        entry
        and entry.get("status") == "active"
        and entry.get("is_active", True) is not False
    )


@user_kb_router.post(
    "/me/knowledge-base",
    status_code=status.HTTP_201_CREATED,
    summary="Create KB entry",
    description="Create a Knowledge Base entry (template, style guide, instructions, etc.).",
)
@api_handler()
async def create_kb_entry(
    request: CreateKBEntryRequest,
    current_user: dict = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_kb_service),
):
    """Create a new Knowledge Base entry for this business."""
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
    business_mode_scope = _business_mode_scope(current_user, business_id)
    check_entitlement(
        action_key=ActionKey.CREATE_KB_ENTRY.value, scope=business_mode_scope
    )

    try:
        result = service.create_entry(
            business_id=business_id,
            user_id=user_id,
            data=request.model_dump(),
        )

        logger.info(
            "KB entry created via API",
            user_id=user_id,
            business_id=business_id,
            entry_id=result.get("entry_id"),
        )
        record_entitled_usage(
            action_key=ActionKey.CREATE_KB_ENTRY.value, scope=business_mode_scope
        )

        return {
            "success": True,
            "message": "Knowledge base entry created!",
            "data": result,
        }

    except ValueError as e:
        raise HTTPException(
            status_code=400, detail={"code": "KB_ERROR", "message": str(e)}
        )


@user_kb_router.get(
    "/me/knowledge-base",
    summary="List KB entries",
    description="List Knowledge Base entries with filtering and pagination.",
)
@api_handler()
async def list_kb_entries(
    entry_type: Optional[str] = None,
    scope: Optional[str] = None,
    is_active: Optional[bool] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "updated_at",
    sort_order: str = "desc",
    current_user: dict = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_kb_service),
):
    """List KB entries for this business."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    result = service.list_entries(
        business_id=business_id,
        entry_type=entry_type,
        scope=scope,
        is_active=is_active,
        search=search,
        page=max(1, page),
        page_size=min(page_size, 50),
        sort_by=sort_by,
        sort_order=sort_order,
    )

    return {"success": True, "data": result}


@user_kb_router.get(
    "/me/knowledge-base/{entry_id}",
    summary="Get KB entry",
    description="Get a specific Knowledge Base entry with full content.",
)
@api_handler()
async def get_kb_entry(
    entry_id: str,
    current_user: dict = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_kb_service),
):
    """Get a KB entry with full content."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    entry = service.get_entry(entry_id, business_id)

    if not entry:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Knowledge base entry not found"},
        )

    return {"success": True, "data": entry}


@user_kb_router.put(
    "/me/knowledge-base/{entry_id}",
    summary="Update KB entry",
    description="Update a Knowledge Base entry. Only provided fields are updated.",
)
@api_handler()
async def update_kb_entry(
    entry_id: str,
    request: UpdateKBEntryRequest,
    current_user: dict = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_kb_service),
):
    """Update a KB entry."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    update_data = request.model_dump(exclude_none=True)

    if not update_data:
        raise HTTPException(
            status_code=400,
            detail={"code": "EMPTY_UPDATE", "message": "No fields to update"},
        )

    result = service.update_entry(entry_id, business_id, update_data)

    if not result:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Knowledge base entry not found"},
        )

    logger.info(
        "KB entry updated via API",
        user_id=current_user.get("sub"),
        business_id=business_id,
        entry_id=entry_id,
    )

    return {"success": True, "message": "Entry updated!", "data": result}


@user_kb_router.delete(
    "/me/knowledge-base/{entry_id}",
    summary="Delete KB entry",
    description="Delete a Knowledge Base entry.",
)
@api_handler()
async def delete_kb_entry(
    entry_id: str,
    current_user: dict = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_kb_service),
):
    """Delete a KB entry."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    deleted = service.delete_entry(entry_id, business_id)

    if not deleted:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Knowledge base entry not found"},
        )

    logger.info(
        "KB entry deleted via API",
        user_id=current_user.get("sub"),
        business_id=business_id,
        entry_id=entry_id,
    )

    return {"success": True, "message": "Entry deleted"}


@user_kb_router.post(
    "/me/knowledge-base/{entry_id}/toggle",
    summary="Toggle KB entry",
    description="Enable or disable a Knowledge Base entry.",
)
@api_handler()
async def toggle_kb_entry(
    entry_id: str,
    current_user: dict = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_kb_service),
):
    """Toggle a KB entry's active state."""
    business_id = current_user.get("business_id")

    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first",
            },
        )

    existing = service.get_entry(entry_id, business_id)
    if not existing:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Knowledge base entry not found"},
        )
    if not _kb_entry_is_active(existing):
        business_mode_scope = _business_mode_scope(current_user, business_id)
        check_entitlement(
            action_key=ActionKey.CREATE_KB_ENTRY.value, scope=business_mode_scope
        )

    result = service.toggle_entry(entry_id, business_id)

    if not result:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Knowledge base entry not found"},
        )

    status_msg = "enabled" if result.get("is_active") else "disabled"
    return {"success": True, "message": f"Entry {status_msg}!", "data": result}
