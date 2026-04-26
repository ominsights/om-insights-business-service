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

from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from api.v1.auth.dependencies import get_current_user
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

logger=StructuredLogger.get_logger("business-service")

router=APIRouter(prefix="/sessions", tags=["chat-sessions"])


# ═══════════════════════════════════════════════════════════════════════════════
# MODELS
# ═══════════════════════════════════════════════════════════════════════════════

class ChatMessage(BaseModel):
	"""Chat message in a session."""
	id: str
	role: str  # 'user' or 'assistant'
	content: str
	timestamp: datetime
	tool_used: Optional[str]=None
	tools_used: List[str]=Field(default_factory=list)
	selected_tools: List[str]=Field(default_factory=list)
	sources: List[Dict[str, Any]]=Field(default_factory=list)
	token_usage: Optional[Dict[str, Any]]=None
	response_mode: Optional[str]=None
	structured_data: Optional[Dict[str, Any]]=None
	context_strategy: Optional[Dict[str, Any]]=None
	cache: Optional[Dict[str, Any]]=None
	execution_warnings: List[Dict[str, Any]]=Field(default_factory=list)
	request_id: Optional[str]=None
	trace_id: Optional[str]=None
	isLoading: Optional[bool]=None  # UI state - not persisted


class ChatSession(BaseModel):
	"""Chat session with messages."""
	id: str
	title: str
	messages: List[ChatMessage]=Field(default_factory=list)
	created_at: datetime
	updated_at: datetime
	document_id: Optional[str]=None  # Set for document-scoped chats


class SessionListItem(BaseModel):
	"""Session summary for list view."""
	id: str
	title: str
	message_count: int
	last_message_preview: Optional[str]=None
	created_at: datetime
	updated_at: datetime
	document_id: Optional[str]=None


class SessionListResponse(BaseModel):
	"""Response for session list."""
	success: bool=True
	sessions: List[SessionListItem]
	total: int


class SessionResponse(BaseModel):
	"""Response for single session."""
	success: bool=True
	session: ChatSession


class CreateSessionRequest(BaseModel):
	"""Request to create a new session."""
	title: Optional[str]="New Chat"


class UpdateSessionRequest(BaseModel):
	"""Request to update session."""
	title: Optional[str]=None


class SaveSessionRequest(BaseModel):
	"""Request to save/sync a session from frontend."""
	id: str
	title: str
	messages: List[ChatMessage]
	created_at: datetime
	updated_at: datetime
	document_id: Optional[str]=None  # Document-scoped session


# ═══════════════════════════════════════════════════════════════════════════════
# ROUTES
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("", response_model=SessionListResponse, summary="List my chat sessions",
			description="Get all chat sessions for the current user.", )
@api_handler()
async def list_sessions(document_id: Optional[str] = None, current_user: dict = Depends(get_current_user), ):
	"""
	List all chat sessions for the current user.
	
	Sessions are scoped by (business_id, user_id) for privacy.
	Optionally filter by document_id for document-specific chats.
	"""
	from container import get_container
	
	business_id=current_user.get("business_id")
	user_id=current_user.get("sub")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	container=get_container()
	
	# Query sessions from MongoDB
	sessions_collection=container.mongodb.db["chat_sessions"]
	query_filter={"business_id": business_id, "user_id": user_id}
	if document_id:
		# Fetch only sessions for this specific document
		query_filter["document_id"]=document_id
	else:
		# Default: exclude document-scoped chat sessions from the main list
		# Document chats use session_id prefix "doc_chat_" — this is the reliable identifier
		# (document_id field may not always be set on older sessions)
		query_filter["session_id"]={"$not": {"$regex": "^doc_chat_"}}
	cursor=sessions_collection.find(query_filter).sort("updated_at", -1)
	
	sessions=[]
	for doc in cursor:
		messages=doc.get("messages", [])
		last_preview=None
		if messages:
			last_msg=messages[-1]
			content=last_msg.get("content", "")
			last_preview=content[:100] + "..." if len(content) > 100 else content
		
		sessions.append(
			SessionListItem(id=doc.get("session_id"), title=doc.get("title", "New Chat"), message_count=len(messages),
							last_message_preview=last_preview,
							created_at=doc.get("created_at", datetime.now(timezone.utc)),
							updated_at=doc.get("updated_at", datetime.now(timezone.utc)),
							document_id=doc.get("document_id"), ))
	
	return SessionListResponse(success=True, sessions=sessions, total=len(sessions))


@router.get("/{session_id}", response_model=SessionResponse, summary="Get chat session",
			description="Get a specific chat session with all messages.", )
@api_handler()
async def get_session(session_id: str, current_user: dict = Depends(get_current_user), ):
	"""Get a specific chat session."""
	from container import get_container
	
	business_id=current_user.get("business_id")
	user_id=current_user.get("sub")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	container=get_container()
	sessions_collection=container.mongodb.db["chat_sessions"]
	
	doc=sessions_collection.find_one({"session_id": session_id, "business_id": business_id, "user_id": user_id})
	
	if not doc:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Session not found"})
	
	messages=[ChatMessage(id=msg.get("id", ""), role=msg.get("role", "user"), content=msg.get("content", ""),
						  timestamp=msg.get("timestamp", datetime.now(timezone.utc)),
						  tool_used=msg.get("tool_used"),
						  tools_used=msg.get("tools_used", []),
						  selected_tools=msg.get("selected_tools", []),
						  sources=msg.get("sources", []),
						  token_usage=msg.get("token_usage"),
						  response_mode=msg.get("response_mode"),
						  structured_data=msg.get("structured_data"),
						  context_strategy=msg.get("context_strategy"),
						  cache=msg.get("cache"),
						  execution_warnings=msg.get("execution_warnings", []),
						  request_id=msg.get("request_id"),
						  trace_id=msg.get("trace_id"))
			  for msg in doc.get("messages", [])]
	
	return SessionResponse(success=True,
						   session=ChatSession(id=doc.get("session_id"), title=doc.get("title", "New Chat"),
											   messages=messages,
											   created_at=doc.get("created_at", datetime.now(timezone.utc)),
											   updated_at=doc.get("updated_at", datetime.now(timezone.utc)),
											   document_id=doc.get("document_id"), ))


@router.post("", response_model=SessionResponse, status_code=status.HTTP_201_CREATED, summary="Create chat session",
			 description="Create a new chat session.", )
@api_handler()
async def create_session(request: CreateSessionRequest, current_user: dict = Depends(get_current_user), ):
	"""Create a new chat session."""
	from container import get_container
	import uuid
	
	business_id=current_user.get("business_id")
	user_id=current_user.get("sub")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	container=get_container()
	sessions_collection=container.mongodb.db["chat_sessions"]
	
	now=datetime.now(timezone.utc)
	session_id=f"session_{int(now.timestamp() * 1000)}_{uuid.uuid4().hex[:8]}"
	
	doc={"session_id": session_id, "business_id": business_id, "user_id": user_id, "title": request.title or "New Chat",
		 "messages": [], "created_at": now, "updated_at": now, }
	
	sessions_collection.insert_one(doc)
	
	logger.info("Chat session created", user_id=user_id, business_id=business_id, session_id=session_id)
	
	return SessionResponse(success=True,
						   session=ChatSession(id=session_id, title=doc["title"], messages=[], created_at=now,
											   updated_at=now, ))


@router.put("/{session_id}", response_model=SessionResponse, summary="Update chat session",
			description="Update session title or sync messages.", )
@api_handler()
async def update_session(session_id: str, request: SaveSessionRequest,
						 current_user: dict = Depends(get_current_user), ):
	"""Update/sync a chat session."""
	from container import get_container
	
	business_id=current_user.get("business_id")
	user_id=current_user.get("sub")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	# Use path parameter session_id, ignore request.id to prevent mismatch attacks
	actual_session_id=session_id
	
	container=get_container()
	sessions_collection=container.mongodb.db["chat_sessions"]
	
	# Filter out loading messages - they shouldn't be persisted
	messages_data=[
		{
			"id": msg.id,
			"role": msg.role,
			"content": msg.content,
			"timestamp": msg.timestamp,
			"tool_used": msg.tool_used,
			"tools_used": msg.tools_used,
			"selected_tools": msg.selected_tools,
			"sources": msg.sources,
			"token_usage": msg.token_usage,
			"response_mode": msg.response_mode,
			"structured_data": msg.structured_data,
			"context_strategy": msg.context_strategy,
			"cache": msg.cache,
			"execution_warnings": msg.execution_warnings,
			"request_id": msg.request_id,
			"trace_id": msg.trace_id,
		}
		for msg in request.messages if not getattr(msg, 'isLoading', False)  # Skip loading placeholders
	]
	
	now=datetime.now(timezone.utc)
	
	# Upsert - create if not exists, update if exists
	set_fields={"title": request.title, "messages": messages_data, "updated_at": now}
	if request.document_id:
		set_fields["document_id"]=request.document_id
	
	result=sessions_collection.update_one(
		{"session_id": actual_session_id, "business_id": business_id, "user_id": user_id}, {"$set": set_fields,
																							"$setOnInsert": {
																								"session_id": actual_session_id,
																								"business_id": business_id,
																								"user_id": user_id,
																								"created_at": request.created_at or now, }},
		upsert=True)
	
	return SessionResponse(success=True,
						   session=ChatSession(id=actual_session_id, title=request.title, messages=request.messages,
											   created_at=request.created_at, updated_at=now, ))


@router.delete("/{session_id}", summary="Delete chat session", description="Delete a chat session.", )
@api_handler()
async def delete_session(session_id: str, current_user: dict = Depends(get_current_user), ):
	"""Delete a chat session."""
	from container import get_container
	
	business_id=current_user.get("business_id")
	user_id=current_user.get("sub")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	container=get_container()
	sessions_collection=container.mongodb.db["chat_sessions"]
	
	result=sessions_collection.delete_one({"session_id": session_id, "business_id": business_id, "user_id": user_id})
	
	if result.deleted_count==0:
		raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Session not found"})
	
	logger.info("Chat session deleted", user_id=user_id, business_id=business_id, session_id=session_id)
	
	return {"success": True, "message": "Session deleted"}


@router.post("/sync", summary="Sync all sessions", description="Bulk sync sessions from frontend to backend.", )
@api_handler()
async def sync_sessions(sessions: List[SaveSessionRequest], current_user: dict = Depends(get_current_user), ):
	"""
	Bulk sync sessions from frontend.
	
	Used when user logs in to sync localStorage sessions to backend.
	Only creates sessions that don't already exist — never overwrites
	existing backend data to prevent stale localStorage from destroying
	newer messages.
	"""
	from container import get_container
	
	business_id=current_user.get("business_id")
	user_id=current_user.get("sub")
	
	if not business_id:
		raise HTTPException(status_code=404,
							detail={"code": "NO_BUSINESS", "message": "You need to register a business first"})
	
	container=get_container()
	sessions_collection=container.mongodb.db["chat_sessions"]
	
	synced_count=0
	now=datetime.now(timezone.utc)
	
	for session in sessions:
		# Filter out loading messages
		messages_data=[{
			"id": msg.id,
			"role": msg.role,
			"content": msg.content,
			"timestamp": msg.timestamp,
			"tool_used": msg.tool_used,
			"tools_used": msg.tools_used,
			"selected_tools": msg.selected_tools,
			"sources": msg.sources,
			"token_usage": msg.token_usage,
			"response_mode": msg.response_mode,
			"structured_data": msg.structured_data,
			"context_strategy": msg.context_strategy,
			"cache": msg.cache,
			"execution_warnings": msg.execution_warnings,
			"request_id": msg.request_id,
			"trace_id": msg.trace_id,
		} for msg in session.messages if not getattr(msg, 'isLoading', False)]
		
		# Check if session already exists on backend
		existing=sessions_collection.find_one(
			{"session_id": session.id, "business_id": business_id, "user_id": user_id}, {"session_id": 1})
		
		if existing:
			# Session already exists — skip to avoid overwriting newer data
			logger.info("Sync skipped existing session", session_id=session.id)
			continue
		
		# Session doesn't exist — insert it
		session_updated_at=session.updated_at or now
		sessions_collection.insert_one(
			{"session_id": session.id, "business_id": business_id, "user_id": user_id, "title": session.title,
			 "messages": messages_data, "created_at": session.created_at or now, "updated_at": session_updated_at, })
		synced_count+=1
	
	logger.info("Sessions synced", user_id=user_id, business_id=business_id, synced_count=synced_count)
	
	return {"success": True, "message": f"Synced {synced_count} sessions", "synced_count": synced_count}
