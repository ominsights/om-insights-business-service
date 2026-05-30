"""
Chat Session Models.

Pydantic models for chat session CRUD operations.
Used by the FastAPI/Mangum chat-session routes.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class ChatMessageModel(BaseModel):
    """Chat message in a session."""

    model_config = ConfigDict(extra="forbid")

    id: str
    role: str
    content: str
    timestamp: datetime
    tool_used: Optional[str] = None
    tools_used: List[str] = Field(default_factory=list)
    selected_tools: List[str] = Field(default_factory=list)
    sources: List[Dict[str, Any]] = Field(default_factory=list)
    token_usage: Optional[Dict[str, Any]] = None
    response_mode: Optional[str] = None
    structured_data: Optional[Dict[str, Any]] = None
    context_strategy: Optional[Dict[str, Any]] = None
    cache: Optional[Dict[str, Any]] = None
    execution_warnings: List[Dict[str, Any]] = Field(default_factory=list)
    request_id: Optional[str] = None
    trace_id: Optional[str] = None
    idempotency_key: Optional[str] = None
    retry_snapshot: Optional[Dict[str, Any]] = None
    is_error: Optional[bool] = None


class ChatSessionModel(BaseModel):
    """Chat session with messages."""

    id: str
    title: str
    messages: List[ChatMessageModel] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    document_id: Optional[str] = None
    active_context: Optional[Dict[str, Any]] = None
    scope_revision: int = 0
    surface: str = "ask_ai"


class SessionListItem(BaseModel):
    """Lightweight session metadata for list view (no messages)."""

    id: str
    title: str
    message_count: int
    last_message_preview: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    document_id: Optional[str] = None
    active_context: Optional[Dict[str, Any]] = None
    scope_revision: int = 0
    surface: str = "ask_ai"


# ── Request Models ────────────────────────────────────────────────────


class CreateSessionRequest(BaseModel):
    """Request to create a new session."""

    title: Optional[str] = "New Chat"


class SaveSessionRequest(BaseModel):
    """Request to save/sync a session from frontend."""

    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    messages: List[ChatMessageModel]
    created_at: datetime
    updated_at: datetime
    document_id: Optional[str] = None
    surface: str = "ask_ai"


# ── Response Models ───────────────────────────────────────────────────


class SessionListResponse(BaseModel):
    """Response for session list."""

    success: bool = True
    sessions: List[SessionListItem]
    total: int


class SessionResponse(BaseModel):
    """Response for single session."""

    success: bool = True
    session: ChatSessionModel


class SessionCleanupResponse(BaseModel):
    """Response for bounded empty-session cleanup."""

    success: bool = True
    deleted_count: int
    affected_business_count: int
    duration_ms: int
    max_delete: int
    older_than_hours: int
