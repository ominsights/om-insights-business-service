"""Ask AI session wiring owned by the chat-sessions bounded area."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from container import Container
    from repositories.chat_sessions import ChatSessionRepository
    from services.chat_sessions.chat_session_service import ChatSessionService


class ChatSessionsContainer:
    """Lazy chat-session dependencies."""

    def __init__(self, root: "Container"):
        self._root = root
        self._chat_session_repo = None
        self._chat_session_service = None

    @property
    def chat_session_repo(self) -> "ChatSessionRepository":
        if self._chat_session_repo is None:
            from repositories.chat_sessions import ChatSessionRepository

            self._chat_session_repo = ChatSessionRepository(self._root.mongodb)
        return self._chat_session_repo

    @property
    def chat_session_service(self) -> "ChatSessionService":
        if self._chat_session_service is None:
            from services.chat_sessions.chat_session_service import ChatSessionService

            self._chat_session_service = ChatSessionService(
                repo=self.chat_session_repo,
                document_repo=self._root.documents.document_repo,
            )
        return self._chat_session_service
