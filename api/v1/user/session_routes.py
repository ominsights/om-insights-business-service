"""
Chat Session API Routes.

Endpoints for managing user chat sessions:
- List sessions for current user
- Get session details
- Create new session
- Delete session
- Sync sessions across devices

Sessions are stored in Context Engine (Redis/MongoDB) but accessed via Business Service.
"""

from typing import Optional, List
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from api.v1.auth.dependencies import get_current_user
from shared_layer.logging import StructuredLogger
from shared_layer.exceptions import api_handler

logger = StructuredLogger.get_logger("business-service")

router = APIRouter(prefix="/sessions", tags=["chat-sessions"])


# ═══════════════════════════════════════════════════════════════════════════════
# MODELS
# ═══════════════════════════════════════════════════════════════════════════════

class ChatMessage(BaseModel):
    """Chat message in a session."""
    id: str
    role: str  # 'user' or 'assistant'
    content: str
    timestamp: datetime
    tool_used: Optional[str] = None
    isLoading: Optional[bool] = None  # UI state - not persisted


class ChatSession(BaseModel):
    """Chat session with messages."""
    id: str
    title: str
    messages: List[ChatMessage] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class SessionListItem(BaseModel):
    """Session summary for list view."""
    id: str
    title: str
    message_count: int
    last_message_preview: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class SessionListResponse(BaseModel):
    """Response for session list."""
    success: bool = True
    sessions: List[SessionListItem]
    total: int


class SessionResponse(BaseModel):
    """Response for single session."""
    success: bool = True
    session: ChatSession


class CreateSessionRequest(BaseModel):
    """Request to create a new session."""
    title: Optional[str] = "New Chat"


class UpdateSessionRequest(BaseModel):
    """Request to update session."""
    title: Optional[str] = None


class SaveSessionRequest(BaseModel):
    """Request to save/sync a session from frontend."""
    id: str
    title: str
    messages: List[ChatMessage]
    created_at: datetime
    updated_at: datetime


# ═══════════════════════════════════════════════════════════════════════════════
# ROUTES
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "",
    response_model=SessionListResponse,
    summary="List my chat sessions",
    description="Get all chat sessions for the current user.",
)
@api_handler()
async def list_sessions(
    current_user: dict = Depends(get_current_user),
):
    """
    List all chat sessions for the current user.
    
    Sessions are scoped by (business_id, user_id) for privacy.
    """
    from api.dependencies import get_container
    
    business_id = current_user.get("business_id")
    user_id = current_user.get("sub")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "NO_BUSINESS",
                "message": "You need to register a business first"
            }
        )
    
    container = get_container()
    
    # Query sessions from MongoDB
    sessions_collection = container.mongodb.db["chat_sessions"]
    cursor = sessions_collection.find(
        {"business_id": business_id, "user_id": user_id}
    ).sort("updated_at", -1)
    
    sessions = []
    for doc in cursor:
        messages = doc.get("messages", [])
        last_preview = None
        if messages:
            last_msg = messages[-1]
            content = last_msg.get("content", "")
            last_preview = content[:100] + "..." if len(content) > 100 else content
        
        sessions.append(SessionListItem(
            id=doc.get("session_id"),
            title=doc.get("title", "New Chat"),
            message_count=len(messages),
            last_message_preview=last_preview,
            created_at=doc.get("created_at", datetime.utcnow()),
            updated_at=doc.get("updated_at", datetime.utcnow()),
        ))
    
    return SessionListResponse(
        success=True,
        sessions=sessions,
        total=len(sessions)
    )


@router.get(
    "/{session_id}",
    response_model=SessionResponse,
    summary="Get chat session",
    description="Get a specific chat session with all messages.",
)
@api_handler()
async def get_session(
    session_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Get a specific chat session."""
    from api.dependencies import get_container
    
    business_id = current_user.get("business_id")
    user_id = current_user.get("sub")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "NO_BUSINESS", "message": "You need to register a business first"}
        )
    
    container = get_container()
    sessions_collection = container.mongodb.db["chat_sessions"]
    
    doc = sessions_collection.find_one({
        "session_id": session_id,
        "business_id": business_id,
        "user_id": user_id
    })
    
    if not doc:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Session not found"}
        )
    
    messages = [
        ChatMessage(
            id=msg.get("id", ""),
            role=msg.get("role", "user"),
            content=msg.get("content", ""),
            timestamp=msg.get("timestamp", datetime.utcnow()),
            tool_used=msg.get("tool_used")
        )
        for msg in doc.get("messages", [])
    ]
    
    return SessionResponse(
        success=True,
        session=ChatSession(
            id=doc.get("session_id"),
            title=doc.get("title", "New Chat"),
            messages=messages,
            created_at=doc.get("created_at", datetime.utcnow()),
            updated_at=doc.get("updated_at", datetime.utcnow()),
        )
    )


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
):
    """Create a new chat session."""
    from api.dependencies import get_container
    import uuid
    
    business_id = current_user.get("business_id")
    user_id = current_user.get("sub")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "NO_BUSINESS", "message": "You need to register a business first"}
        )
    
    container = get_container()
    sessions_collection = container.mongodb.db["chat_sessions"]
    
    now = datetime.utcnow()
    session_id = f"session_{int(now.timestamp() * 1000)}_{uuid.uuid4().hex[:8]}"
    
    doc = {
        "session_id": session_id,
        "business_id": business_id,
        "user_id": user_id,
        "title": request.title or "New Chat",
        "messages": [],
        "created_at": now,
        "updated_at": now,
    }
    
    sessions_collection.insert_one(doc)
    
    logger.info(
        "Chat session created",
        user_id=user_id,
        business_id=business_id,
        session_id=session_id
    )
    
    return SessionResponse(
        success=True,
        session=ChatSession(
            id=session_id,
            title=doc["title"],
            messages=[],
            created_at=now,
            updated_at=now,
        )
    )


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
):
    """Update/sync a chat session."""
    from api.dependencies import get_container
    
    business_id = current_user.get("business_id")
    user_id = current_user.get("sub")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "NO_BUSINESS", "message": "You need to register a business first"}
        )
    
    # Use path parameter session_id, ignore request.id to prevent mismatch attacks
    actual_session_id = session_id
    
    container = get_container()
    sessions_collection = container.mongodb.db["chat_sessions"]
    
    # Filter out loading messages - they shouldn't be persisted
    messages_data = [
        {
            "id": msg.id,
            "role": msg.role,
            "content": msg.content,
            "timestamp": msg.timestamp,
            "tool_used": msg.tool_used
        }
        for msg in request.messages
        if not getattr(msg, 'isLoading', False)  # Skip loading placeholders
    ]
    
    now = datetime.utcnow()
    
    # Upsert - create if not exists, update if exists
    result = sessions_collection.update_one(
        {"session_id": actual_session_id, "business_id": business_id, "user_id": user_id},
        {
            "$set": {
                "title": request.title,
                "messages": messages_data,
                "updated_at": now,
            },
            "$setOnInsert": {
                "session_id": actual_session_id,
                "business_id": business_id,
                "user_id": user_id,
                "created_at": request.created_at or now,
            }
        },
        upsert=True
    )
    
    return SessionResponse(
        success=True,
        session=ChatSession(
            id=actual_session_id,
            title=request.title,
            messages=request.messages,
            created_at=request.created_at,
            updated_at=now,
        )
    )


@router.delete(
    "/{session_id}",
    summary="Delete chat session",
    description="Delete a chat session.",
)
@api_handler()
async def delete_session(
    session_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Delete a chat session."""
    from api.dependencies import get_container
    
    business_id = current_user.get("business_id")
    user_id = current_user.get("sub")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "NO_BUSINESS", "message": "You need to register a business first"}
        )
    
    container = get_container()
    sessions_collection = container.mongodb.db["chat_sessions"]
    
    result = sessions_collection.delete_one({
        "session_id": session_id,
        "business_id": business_id,
        "user_id": user_id
    })
    
    if result.deleted_count == 0:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Session not found"}
        )
    
    logger.info(
        "Chat session deleted",
        user_id=user_id,
        business_id=business_id,
        session_id=session_id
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
):
    """
    Bulk sync sessions from frontend.
    
    Used when user logs in to sync localStorage sessions to backend.
    """
    from api.dependencies import get_container
    
    business_id = current_user.get("business_id")
    user_id = current_user.get("sub")
    
    if not business_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "NO_BUSINESS", "message": "You need to register a business first"}
        )
    
    container = get_container()
    sessions_collection = container.mongodb.db["chat_sessions"]
    
    synced_count = 0
    now = datetime.utcnow()
    
    for session in sessions:
        # Filter out loading messages
        messages_data = [
            {
                "id": msg.id,
                "role": msg.role,
                "content": msg.content,
                "timestamp": msg.timestamp,
                "tool_used": msg.tool_used
            }
            for msg in session.messages
            if not getattr(msg, 'isLoading', False)
        ]
        
        sessions_collection.update_one(
            {"session_id": session.id, "business_id": business_id, "user_id": user_id},
            {
                "$set": {
                    "title": session.title,
                    "messages": messages_data,
                    "updated_at": now,
                },
                "$setOnInsert": {
                    "session_id": session.id,
                    "business_id": business_id,
                    "user_id": user_id,
                    "created_at": session.created_at or now,
                }
            },
            upsert=True
        )
        synced_count += 1
    
    logger.info(
        "Sessions synced",
        user_id=user_id,
        business_id=business_id,
        synced_count=synced_count
    )
    
    return {
        "success": True,
        "message": f"Synced {synced_count} sessions",
        "synced_count": synced_count
    }
