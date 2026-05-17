"""Ask AI session wiring owned by the chat-sessions bounded area."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from container import Container
    from repositories.chat_sessions import ChatSessionRepository, TurnSignalRepository
    from services.chat_sessions.chat_session_service import ChatSessionService
    from services.chat_sessions.turn_signal_service import TurnSignalService


class ChatSessionsContainer:
    """Lazy chat-session and turn-signal dependencies."""

    def __init__(self, root: "Container"):
        self._root = root
        self._chat_session_repo = None
        self._turn_signal_repo = None
        self._chat_session_service = None
        self._turn_signal_service = None

    @property
    def chat_session_repo(self) -> "ChatSessionRepository":
        if self._chat_session_repo is None:
            from repositories.chat_sessions import ChatSessionRepository

            self._chat_session_repo = ChatSessionRepository(self._root.mongodb)
        return self._chat_session_repo

    @property
    def turn_signal_repo(self) -> "TurnSignalRepository":
        if self._turn_signal_repo is None:
            from repositories.chat_sessions import TurnSignalRepository

            self._turn_signal_repo = TurnSignalRepository(
                self._root.mongodb,
                collection_name=self._root.settings.turn_signals_collection,
                ttl_days=self._root.settings.turn_signals_ttl_days,
            )
        return self._turn_signal_repo

    @property
    def chat_session_service(self) -> "ChatSessionService":
        if self._chat_session_service is None:
            from services.chat_sessions.chat_session_service import ChatSessionService

            self._chat_session_service = ChatSessionService(
                repo=self.chat_session_repo,
                document_repo=self._root.documents.document_repo,
            )
        return self._chat_session_service

    @property
    def turn_signal_service(self) -> "TurnSignalService":
        if self._turn_signal_service is None:
            from services.chat_sessions.turn_signal_service import TurnSignalService

            self._turn_signal_service = TurnSignalService(
                repo=self.turn_signal_repo,
                kb_repo=self._root.knowledge_base.knowledge_base_repo,
            )
        return self._turn_signal_service
