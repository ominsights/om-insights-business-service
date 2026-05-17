"""Knowledge Base side effects.

KB workflow changes affect durable plan resource counts and Context Engine
caches. Those effects are service-layer concerns, kept out of repositories.
"""

from __future__ import annotations

from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class KnowledgeBaseSideEffectsMixin:
    """Resource-count and cache-invalidation helpers for KB workflows."""

    def _record_kb_transition(
        self,
        *,
        business_id: str,
        entry_id: str,
        before: str | None,
        after: str | None,
        source: str,
    ) -> None:
        before_active = before == "active"
        after_active = after == "active"
        if before_active == after_active:
            return
        self._record_kb_delta(
            business_id=business_id,
            entry_id=entry_id,
            delta=1 if after_active else -1,
            source=source,
        )

    def _record_kb_delta(
        self,
        *,
        business_id: str,
        entry_id: str,
        delta: int,
        source: str,
    ) -> None:
        if not self._resource_counter_service:
            return
        self._resource_counter_service.record_delta(
            business_id=business_id,
            resource="kb_entries",
            delta=delta,
            source=source,
            idempotency_key=f"{source}:{entry_id}",
            metadata={"entry_id": entry_id},
        )

    def _invalidate_context_cache(self, business_id: str) -> None:
        """Notify Context Engine to clear cached answers for this business."""
        if not self._context_engine_adapter:
            logger.warning(
                "Skipping cache invalidation — ContextEngineAdapter missing.",
                component="KnowledgeBaseService",
                operation="invalidate_context_cache",
                business_id=business_id,
            )
            return
        self._context_engine_adapter.invalidate_cache(business_id, source="KnowledgeBaseService")
