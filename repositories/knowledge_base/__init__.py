"""Knowledge Base repositories.

KB repositories own tenant-scoped style, policy, and memory entries consumed by
Context Engine through Business Service resolve APIs. Query shapes here must
stay efficient because AI turns can read this package on hot paths.
"""

from repositories.knowledge_base.knowledge_base_repository import KnowledgeBaseRepository

__all__ = ["KnowledgeBaseRepository"]
