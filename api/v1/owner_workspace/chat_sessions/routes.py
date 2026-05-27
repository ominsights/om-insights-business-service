"""
Chat Session API Routes (FastAPI).

Endpoints for managing user chat sessions:
- List sessions (lightweight metadata)
- Get session details (full messages)
- Create new session
- Update/save session
- Delete session
- Sync sessions across devices

Production uses the Mangum FastAPI handler, so these routes are the canonical
HTTP shell around ChatSessionService.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.auth.dependencies import get_current_admin, get_current_user
from api.v1.owner_workspace.dependencies import get_chat_session_service
from models.chat_sessions.schemas import (
    ChatSessionModel,
    CreateSessionRequest,
    SaveSessionRequest,
    SessionCleanupResponse,
    SessionListItem,
    SessionListResponse,
    SessionResponse,
)
from services.chat_sessions.chat_session_service import ChatSessionService

logger = StructuredLogger.get_logger("business-service")

router = APIRouter(prefix="/sessions", tags=["chat-sessions"])


def _require_business(current_user: dict) -> tuple[str, str]:
    """Extract business_id and user_id or raise 404."""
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
    return business_id, user_id


# ═══════════════════════════════════════════════════════════════════════
# ROUTES
# ═══════════════════════════════════════════════════════════════════════


@router.get(
    "",
    response_model=SessionListResponse,
    summary="List my chat sessions",
    description="Get lightweight session metadata for the sidebar.",
)
@api_handler()
async def list_sessions(
    document_id: Optional[str] = None,
    include_record_scoped: bool = Query(False),
    limit: int = Query(20, ge=1, le=50),
    page: int = Query(1, ge=1),
    current_user: dict = Depends(get_current_user),
    service: ChatSessionService = Depends(get_chat_session_service),
):
    business_id, user_id = _require_business(current_user)
    result = service.list_sessions(
        business_id,
        user_id,
        document_id=document_id,
        include_record_scoped=include_record_scoped,
        limit=limit,
        page=page,
    )
    sessions = [
        SessionListItem(
            id=s["session_id"],
            title=s["title"],
            message_count=s["message_count"],
            last_message_preview=s.get("last_message_preview"),
            created_at=s["created_at"],
            updated_at=s["updated_at"],
            document_id=s.get("document_id"),
        )
        for s in result["sessions"]
    ]
    return SessionListResponse(success=True, sessions=sessions, total=result["total"])


@router.get(
    "/{session_id}",
    response_model=SessionResponse,
    summary="Get chat session",
    description="Get a specific chat session with all messages.",
)
@api_handler()
async def get_session(
    session_id: str,
    allow_missing_scoped: bool = Query(False),
    current_user: dict = Depends(get_current_user),
    service: ChatSessionService = Depends(get_chat_session_service),
):
    business_id, user_id = _require_business(current_user)
    session = service.get_session(session_id, business_id, user_id)
    if not session:
        if session_id.startswith("doc_chat_"):
            empty_session = service.empty_document_session(session_id, business_id)
            if empty_session:
                return SessionResponse(success=True, session=ChatSessionModel(**empty_session))
        if allow_missing_scoped:
            empty_session = service.empty_scoped_session(session_id)
            if empty_session:
                return SessionResponse(success=True, session=ChatSessionModel(**empty_session))
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Session not found"},
        )
    return SessionResponse(success=True, session=ChatSessionModel(**session))


@router.post(
    "",
    response_model=SessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create chat session",
    description="Create a new chat session.",
)
@api_handler()
async def create_session(
    request: CreateSessionRequest,
    current_user: dict = Depends(get_current_user),
    service: ChatSessionService = Depends(get_chat_session_service),
):
    business_id, user_id = _require_business(current_user)
    session = service.create_session(business_id, user_id, title=request.title or "New Chat")
    return SessionResponse(success=True, session=ChatSessionModel(**session))


@router.delete(
    "/cleanup",
    response_model=SessionCleanupResponse,
    summary="Cleanup empty chat sessions",
    description="Admin-only bounded cleanup for empty sessions older than the configured threshold.",
)
@api_handler()
async def cleanup_empty_sessions(
    max_delete: int = Query(500, ge=1, le=1000),
    older_than_hours: int = Query(24, ge=1, le=24 * 30),
    business_id: Optional[str] = None,
    current_admin: dict = Depends(get_current_admin),
    service: ChatSessionService = Depends(get_chat_session_service),
):
    result = service.cleanup_empty_sessions(
        max_delete=max_delete,
        older_than_hours=older_than_hours,
        business_id=business_id,
    )
    logger.info(
        "Admin requested empty chat session cleanup",
        admin_id=current_admin.get("sub"),
        deleted_count=result["deleted_count"],
    )
    return SessionCleanupResponse(success=True, **result)


@router.put(
    "/{session_id}",
    response_model=SessionResponse,
    summary="Update chat session",
    description="Update session title or sync messages.",
)
@api_handler()
async def update_session(
    session_id: str,
    request: SaveSessionRequest,
    current_user: dict = Depends(get_current_user),
    service: ChatSessionService = Depends(get_chat_session_service),
):
    business_id, user_id = _require_business(current_user)
    session = service.save_session(
        session_id=session_id,
        business_id=business_id,
        user_id=user_id,
        title=request.title,
        messages=request.messages,
        created_at=request.created_at,
        document_id=request.document_id,
    )
    return SessionResponse(success=True, session=ChatSessionModel(**session))


@router.delete(
    "/{session_id}",
    summary="Delete chat session",
    description="Delete a chat session.",
)
@api_handler()
async def delete_session(
    session_id: str,
    current_user: dict = Depends(get_current_user),
    service: ChatSessionService = Depends(get_chat_session_service),
):
    business_id, user_id = _require_business(current_user)
    if not service.delete_session(session_id, business_id, user_id):
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Session not found"},
        )
    return {"success": True, "message": "Session deleted"}


@router.post(
    "/sync",
    summary="Sync all sessions",
    description="Bulk sync sessions from frontend to backend.",
)
@api_handler()
async def sync_sessions(
    sessions: List[SaveSessionRequest],
    current_user: dict = Depends(get_current_user),
    service: ChatSessionService = Depends(get_chat_session_service),
):
    business_id, user_id = _require_business(current_user)
    synced_count = service.sync_sessions(business_id, user_id, sessions)
    return {
        "success": True,
        "message": f"Synced {synced_count} sessions",
        "synced_count": synced_count,
    }
