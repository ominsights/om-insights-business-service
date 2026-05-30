"""
Chat Session Service.

Business logic for chat session CRUD, title updates, and listing.
Delegates all data access to ChatSessionRepository.
"""

import hashlib
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import DuplicateKeyError
from shared_layer.logging import StructuredLogger

from repositories.chat_sessions import ChatSessionRepository
from repositories.documents import DocumentRepository
from services.ask_ai.session_scope import default_session_scope, normalize_session_scope
from services.chat_sessions.ports import (
    ChatSessionClientSessionRequiredError,
    ChatSessionInFlightError,
    ChatSessionNotFoundError,
    QueryTurnRecorderPort,
)

logger = StructuredLogger.get_logger("business-service")

QUERY_LOCK_TTL_SECONDS = 180


def _message_to_doc(msg) -> Dict[str, Any]:
    """Convert a Pydantic ChatMessageModel (or dict) to a persistence dict."""
    if isinstance(msg, dict):
        d = dict(msg)
    else:
        d = {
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
            "idempotency_key": getattr(msg, "idempotency_key", None),
            "retry_snapshot": getattr(msg, "retry_snapshot", None),
            "is_error": getattr(msg, "is_error", None),
        }
    d.pop("isLoading", None)
    return d


def _hash_identifier(value: Any) -> str:
    """Return a short, stable, non-reversible identifier for logs."""
    raw = str(value or "").encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def _preview_from_messages(messages: List[Dict[str, Any]]) -> Optional[str]:
    """Return a short preview from the last non-empty persisted message."""
    for msg in reversed(messages or []):
        content = str(msg.get("content") or "").strip()
        if content:
            return (content[:100] + "...") if len(content) > 100 else content
    return None


def _title_from_query(query: str) -> str:
    """Generate a compact fallback title for server-created sessions."""
    words = str(query or "New Chat").strip().split()[:5]
    title = " ".join(words) or "New Chat"
    return (title[:30] + "...") if len(title) > 30 else title


def _active_context_from_doc(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Return the stored active context in the canonical shape."""
    return normalize_session_scope(doc.get("active_context") or doc.get("session_scope"))


def _normalize_tool_names(tools: Any) -> List[str]:
    """Return stable tool names from CE response shapes without trusting display text."""
    names: List[str] = []
    for tool in tools or []:
        if isinstance(tool, dict):
            value = tool.get("tool_slug") or tool.get("slug") or tool.get("tool_name") or tool.get("name")
        else:
            value = tool
        if value is None:
            continue
        text = str(value).strip()
        if text:
            names.append(text)
    return names


class ChatSessionService(QueryTurnRecorderPort):
    """
    Stateless service for chat session operations.

    Constructor-injected with ChatSessionRepository.
    Never raises HTTPException — raises ValueError for validation issues.
    """

    def __init__(self, repo: ChatSessionRepository, document_repo: Optional[DocumentRepository] = None):
        self._repo = repo
        self._document_repo = document_repo

    def _session_from_doc(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        """Map a persisted chat-session document into the API response shape."""
        messages = []
        for msg in doc.get("messages", []):
            messages.append(
                {
                    "id": msg.get("id", ""),
                    "role": msg.get("role", "user"),
                    "content": msg.get("content", ""),
                    "timestamp": msg.get("timestamp", datetime.now(timezone.utc)),
                    "tool_used": msg.get("tool_used"),
                    "tools_used": msg.get("tools_used", []),
                    "selected_tools": msg.get("selected_tools", []),
                    "sources": msg.get("sources", []),
                    "token_usage": msg.get("token_usage"),
                    "response_mode": msg.get("response_mode"),
                    "structured_data": msg.get("structured_data"),
                    "context_strategy": msg.get("context_strategy"),
                    "cache": msg.get("cache"),
                    "execution_warnings": msg.get("execution_warnings", []),
                    "request_id": msg.get("request_id"),
                    "trace_id": msg.get("trace_id"),
                    "idempotency_key": msg.get("idempotency_key"),
                    "retry_snapshot": msg.get("retry_snapshot"),
                    "is_error": msg.get("is_error"),
                }
            )

        active_context = _active_context_from_doc(doc)
        surface = doc.get("surface") or "ask_ai"
        document_id = doc.get("document_id") if surface == "document_chat" else None
        return {
            "id": doc.get("session_id"),
            "title": doc.get("title", "New Chat"),
            "messages": messages,
            "created_at": doc.get("created_at", datetime.now(timezone.utc)),
            "updated_at": doc.get("updated_at", datetime.now(timezone.utc)),
            "document_id": document_id,
            "active_context": active_context,
            "scope_revision": int(doc.get("scope_revision") or active_context.get("revision") or 0),
            "surface": surface,
        }

    # ── List ──────────────────────────────────────────────────────────

    def list_sessions(
        self,
        business_id: str,
        user_id: str,
        *,
        document_id: Optional[str] = None,
        limit: int = 20,
        page: int = 1,
    ) -> Dict[str, Any]:
        """Return lightweight session list for the sidebar."""
        skip = (page - 1) * limit
        items, total = self._repo.list_lightweight(
            business_id,
            user_id,
            document_id=document_id,
            limit=limit,
            skip=skip,
        )
        return {"sessions": items, "total": total}

    # ── Get ───────────────────────────────────────────────────────────

    def get_session(self, session_id: str, business_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        """Return full session with messages, or None if not found."""
        doc = self._repo.get_by_id(session_id, business_id, user_id)
        if not doc:
            return None
        return self._session_from_doc(doc)

    # ── Create ────────────────────────────────────────────────────────

    def create_session(
        self,
        business_id: str,
        user_id: str,
        title: str = "New Chat",
        *,
        session_scope: Optional[Dict[str, Any]] = None,
        client_session_id: Optional[str] = None,
        surface: str = "ask_ai",
        document_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a new empty session. Returns the session dict."""
        now = datetime.now(timezone.utc)
        session_id = f"session_{int(now.timestamp() * 1000)}_{uuid.uuid4().hex[:8]}"
        active_context = normalize_session_scope(session_scope)
        normalized_surface = "document_chat" if surface == "document_chat" and document_id else "ask_ai"
        doc = {
            "session_id": session_id,
            "business_id": business_id,
            "user_id": user_id,
            "title": title,
            "messages": [],
            "message_count": 0,
            "last_message_preview": None,
            "session_scope": active_context,
            "active_context": active_context,
            "scope_revision": int(active_context.get("revision") or 0),
            "surface": normalized_surface,
            "document_id": document_id if normalized_surface == "document_chat" else None,
            "created_at": now,
            "updated_at": now,
        }
        if client_session_id:
            doc["initial_client_session_id"] = client_session_id

        try:
            self._repo.create(doc)
        except DuplicateKeyError:
            if client_session_id:
                existing = self._repo.get_by_client_session_id(client_session_id, business_id, user_id)
                if existing:
                    return self._session_from_doc(existing)
            raise

        logger.info("Chat session created", user_id=user_id, business_id=business_id, session_id=session_id)

        return {
            "id": session_id,
            "title": title,
            "messages": [],
            "created_at": now,
            "updated_at": now,
            "document_id": document_id if normalized_surface == "document_chat" else None,
            "active_context": active_context,
            "scope_revision": int(active_context.get("revision") or 0),
            "surface": normalized_surface,
        }

    def ensure_query_session(
        self,
        *,
        business_id: str,
        user_id: str,
        session_id: Optional[str],
        client_session_id: Optional[str],
        first_query: str,
    ) -> Dict[str, Any]:
        """Load or create the canonical session for a `/v1/query` call."""
        clean_session_id = str(session_id or "").strip()
        clean_client_id = str(client_session_id or "").strip()
        if clean_session_id:
            doc = self._repo.get_by_id(clean_session_id, business_id, user_id)
            if doc:
                return self.get_session(clean_session_id, business_id, user_id) or {
                    "id": clean_session_id,
                    "active_context": default_session_scope(),
                }
            raise ChatSessionNotFoundError(clean_session_id)

        if clean_client_id:
            doc = self._repo.get_by_client_session_id(clean_client_id, business_id, user_id)
            if doc:
                return self.get_session(doc["session_id"], business_id, user_id) or {
                    "id": doc["session_id"],
                    "active_context": _active_context_from_doc(doc),
                }
        else:
            raise ChatSessionClientSessionRequiredError("client_session_id is required for first-turn query sessions")

        return self.create_session(
            business_id,
            user_id,
            title=_title_from_query(first_query),
            client_session_id=clean_client_id or None,
        )

    def update_session_scope(
        self,
        *,
        session_id: str,
        business_id: str,
        user_id: str,
        session_scope: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Persist a normalized active context and return it."""
        normalized = normalize_session_scope(session_scope)
        updated = self._repo.update_session_scope(
            session_id=session_id,
            business_id=business_id,
            user_id=user_id,
            session_scope=normalized,
            updated_at=datetime.now(timezone.utc),
        )
        if not updated:
            raise ChatSessionNotFoundError(session_id)
        return normalized

    def acquire_query_lock(
        self,
        *,
        session_id: str,
        business_id: str,
        user_id: str,
    ) -> Dict[str, Any]:
        """Acquire one in-flight query slot for a canonical session."""
        lock_id = f"query_lock_{uuid.uuid4().hex}"
        acquired_at = datetime.now(timezone.utc)
        expires_at = acquired_at + timedelta(seconds=QUERY_LOCK_TTL_SECONDS)
        acquired = self._repo.acquire_query_lock(
            session_id=session_id,
            business_id=business_id,
            user_id=user_id,
            lock_id=lock_id,
            acquired_at=acquired_at,
            expires_at=expires_at,
        )
        if acquired:
            return {
                "session_id": session_id,
                "lock_id": lock_id,
                "acquired_at": acquired_at,
                "expires_at": expires_at,
            }

        if not self._repo.get_by_id(session_id, business_id, user_id):
            raise ChatSessionNotFoundError(session_id)
        raise ChatSessionInFlightError(session_id)

    def release_query_lock(
        self,
        *,
        session_id: str,
        business_id: str,
        user_id: str,
        lock_id: str,
    ) -> None:
        """Best-effort release of an in-flight query slot."""
        if not session_id or not lock_id:
            return
        self._repo.release_query_lock(
            session_id=session_id,
            business_id=business_id,
            user_id=user_id,
            lock_id=lock_id,
        )

    # ── Rename ────────────────────────────────────────────────────────

    def rename_session(
        self,
        session_id: str,
        business_id: str,
        user_id: str,
        *,
        title: str,
    ) -> Optional[Dict[str, Any]]:
        """Rename a session without replacing its message history."""
        clean_title = str(title or "").strip() or "New Chat"
        doc = self._repo.update_title(
            session_id=session_id,
            business_id=business_id,
            user_id=user_id,
            title=clean_title,
            updated_at=datetime.now(timezone.utc),
        )
        if not doc:
            return None
        doc["title"] = clean_title
        return self._session_from_doc(doc)

    def record_query_turn(
        self,
        *,
        session_id: Optional[str],
        business_id: str,
        user_id: str,
        query: str,
        response_payload: Dict[str, Any],
        request_id: Optional[str],
        trace_id: Optional[str],
        idempotency_key: Optional[str],
        selected_tools: Optional[List[str]] = None,
        document_id: Optional[str] = None,
        session_scope: Optional[Dict[str, Any]] = None,
        surface: str = "ask_ai",
    ) -> Dict[str, Any]:
        """
        Persist a successful `/v1/query` turn from the server boundary.

        The UI still saves full sessions for normal live updates, but this
        server-side append prevents long-running answers from being lost when
        the browser navigates, refreshes, or cancels before the response handler
        commits the turn.
        """
        if not session_id:
            return {"persisted": False, "reason": "missing_session_id"}

        data = response_payload.get("data") if isinstance(response_payload.get("data"), dict) else {}
        response_text = str(data.get("response") or data.get("answer") or "").strip()
        if not response_text:
            return {"persisted": False, "reason": "missing_response_text"}

        now = datetime.now(timezone.utc)
        safe_request_id = str(request_id or f"query_{int(now.timestamp() * 1000)}")
        dedupe_key = str(idempotency_key or safe_request_id)
        tools_used = _normalize_tool_names(data.get("tools_used"))
        selected = [str(tool).strip() for tool in (selected_tools or []) if str(tool).strip()]
        cache = data.get("cache")
        if cache is None and ("cache_hit" in data or "cache_tier" in data):
            cache = {"hit": bool(data.get("cache_hit")), "tier": data.get("cache_tier")}

        user_message = {
            "id": f"{safe_request_id}_user",
            "role": "user",
            "content": query,
            "timestamp": now,
            "selected_tools": selected,
            "idempotency_key": idempotency_key,
            "dedupe_key": dedupe_key,
            "request_id": safe_request_id,
            "trace_id": trace_id,
        }
        assistant_message = {
            "id": f"{safe_request_id}_assistant",
            "role": "assistant",
            "content": response_text,
            "timestamp": now,
            "tool_used": tools_used[0] if tools_used else None,
            "tools_used": tools_used,
            "selected_tools": selected,
            "sources": data.get("sources") or [],
            "token_usage": data.get("token_usage"),
            "response_mode": data.get("response_mode"),
            "structured_data": data.get("structured_data"),
            "context_strategy": data.get("context_strategy"),
            "cache": cache,
            "execution_warnings": data.get("execution_warnings") or [],
            "request_id": data.get("request_id") or safe_request_id,
            "trace_id": data.get("trace_id") or trace_id,
            "idempotency_key": idempotency_key,
            "dedupe_key": dedupe_key,
        }

        active_scope = normalize_session_scope(session_scope)
        normalized_surface = "document_chat" if surface == "document_chat" and document_id else "ask_ai"
        persisted_document_id = document_id if normalized_surface == "document_chat" else None
        appended = self._repo.append_messages_once(
            session_id=session_id,
            business_id=business_id,
            user_id=user_id,
            messages=[user_message, assistant_message],
            dedupe_key=dedupe_key,
            title_on_insert=_title_from_query(query),
            created_at=now,
            updated_at=now,
            last_message_preview=_preview_from_messages([assistant_message]),
            document_id=persisted_document_id,
            session_scope=active_scope,
            surface=normalized_surface,
        )
        if not appended:
            logger.info(
                "Query turn skipped because chat session no longer exists",
                business_id=business_id,
                user_id=user_id,
                session_id=session_id,
                request_id=safe_request_id,
            )
            return {"persisted": False, "reason": "session_missing"}

        logger.info(
            "Query turn persisted to chat session",
            business_id=business_id,
            user_id=user_id,
            session_id=session_id,
            request_id=safe_request_id,
            source_count=len(assistant_message["sources"]),
            tool_count=len(tools_used),
            document_scoped=bool(persisted_document_id),
        )
        return {"persisted": True, "reason": "recorded"}

    # ── Delete ────────────────────────────────────────────────────────

    def delete_session(self, session_id: str, business_id: str, user_id: str) -> bool:
        """Delete a session. Returns True if removed."""
        deleted = self._repo.delete(session_id, business_id, user_id)
        if deleted:
            logger.info("Chat session deleted", user_id=user_id, business_id=business_id, session_id=session_id)
        return deleted

    # ── Cleanup ───────────────────────────────────────────────────────

    def cleanup_empty_sessions(
        self,
        *,
        max_delete: int = 500,
        older_than_hours: int = 24,
        business_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Delete empty sessions older than the configured threshold.

        The cleanup is intentionally bounded and index-backed. It only deletes
        sessions with stored message_count=0 so the job never scans large
        message arrays under production traffic.
        """
        start = time.monotonic()
        safe_max_delete = max(1, min(int(max_delete or 500), 1000))
        safe_older_than_hours = max(1, int(older_than_hours or 24))
        cutoff = datetime.now(timezone.utc) - timedelta(hours=safe_older_than_hours)

        candidates = self._repo.find_empty_sessions_for_cleanup(
            cutoff=cutoff,
            max_delete=safe_max_delete,
            business_id=business_id,
        )
        deleted_count = self._repo.delete_sessions_by_ids([doc["_id"] for doc in candidates])
        affected_businesses = {str(doc.get("business_id", "")) for doc in candidates if doc.get("business_id")}

        duration_ms = int((time.monotonic() - start) * 1000)
        logger.info(
            "Empty chat session cleanup complete",
            deleted_count=deleted_count,
            affected_business_count=len(affected_businesses),
            affected_business_hashes=[_hash_identifier(bid) for bid in sorted(affected_businesses)[:20]],
            scoped_business_hash=_hash_identifier(business_id) if business_id else None,
            max_delete=safe_max_delete,
            older_than_hours=safe_older_than_hours,
            duration_ms=duration_ms,
        )

        return {
            "deleted_count": deleted_count,
            "affected_business_count": len(affected_businesses),
            "duration_ms": duration_ms,
            "max_delete": safe_max_delete,
            "older_than_hours": safe_older_than_hours,
        }
