"""Common cross-boundary wiring for shared application services."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from container import Container
    from repositories.common import OutboxEventRepository
    from services.common.outbox_service import OutboxService


class CommonContainer:
    """Common services that are deliberately not owned by one product domain."""

    def __init__(self, root: "Container"):
        self._root = root
        self._outbox_event_repo = None
        self._outbox_service = None

    @property
    def outbox_event_repo(self) -> "OutboxEventRepository":
        if self._outbox_event_repo is None:
            from repositories.common import OutboxEventRepository

            self._outbox_event_repo = OutboxEventRepository(self._root.mongodb)
        return self._outbox_event_repo

    @property
    def outbox_service(self) -> "OutboxService":
        if self._outbox_service is None:
            from services.common.outbox_service import OutboxService

            self._outbox_service = OutboxService(self.outbox_event_repo)
        return self._outbox_service
