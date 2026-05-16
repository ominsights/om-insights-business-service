"""
Turn signal service.

Owns append-only ingestion of post-query analytics events and folds KB
usage feedback into the same internal write path.
"""

from datetime import datetime, timezone
from typing import Any, Dict

from shared_layer.logging import StructuredLogger

from models.turn_signals import TurnSignalRequest
from repositories.knowledge_base_repository import KnowledgeBaseRepository
from repositories.turn_signal_repository import TurnSignalRepository

logger=StructuredLogger.get_logger("business-service")


class TurnSignalService:
    """Business logic for CE-emitted turn analytics signals."""

    def __init__(self, repo: TurnSignalRepository, kb_repo: KnowledgeBaseRepository):
        self._repo=repo
        self._kb_repo=kb_repo

    def track_turn(self, business_id: str, request: TurnSignalRequest) -> Dict[str, Any]:
        """Persist one raw turn signal and fold in KB usage increments."""
        doc=request.model_dump()
        doc["business_id"]=business_id
        doc["timestamp"]=datetime.now(timezone.utc)

        self._repo.insert(doc)

        kb_entry_ids=list(request.kb_entry_ids or [])
        if kb_entry_ids:
            self._kb_repo.bulk_increment_usage(kb_entry_ids)

        logger.info(
            "Turn signal recorded",
            business_id=business_id,
            request_id=request.request_id,
            session_id=request.session_id,
            query_type=request.query_type,
            tool_count=len(request.tools_selected or []),
            kb_entry_count=len(kb_entry_ids),
            persistence_status=request.persistence_status,
        )

        return {
            "ingested": True,
            "kb_usage_incremented": bool(kb_entry_ids),
            "kb_entry_count": len(kb_entry_ids),
        }
