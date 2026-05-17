"""Knowledge Base wiring owned by the KB bounded area."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from container import Container
    from repositories.knowledge_base import KnowledgeBaseRepository
    from services.knowledge_base.knowledge_base_service import KnowledgeBaseService


class KnowledgeBaseContainer:
    """Lazy KB dependencies behind one owner-local boundary."""

    def __init__(self, root: "Container"):
        self._root = root
        self._repo = None
        self._service = None

    @property
    def knowledge_base_repo(self) -> "KnowledgeBaseRepository":
        if self._repo is None:
            from repositories.knowledge_base import KnowledgeBaseRepository

            self._repo = KnowledgeBaseRepository(self._root.mongodb)
        return self._repo

    @property
    def knowledge_base_service(self) -> "KnowledgeBaseService":
        if self._service is None:
            from services.knowledge_base.knowledge_base_service import KnowledgeBaseService

            self._service = KnowledgeBaseService(
                repo=self.knowledge_base_repo,
                settings=self._root.settings,
                max_entries=getattr(self._root.settings, "max_kb_entries_per_business", 50),
                context_engine_adapter=self._root.context_engine_adapter,
                resource_counter_service=self._root.billing_entitlements.resource_counter_service,
            )
        return self._service
