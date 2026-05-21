"""Service for observe-only post-turn learning observations."""

import hashlib
from datetime import datetime, timezone
from typing import Any, Dict

from shared_layer.logging import StructuredLogger

from models.learning_observations import (
    LearningObservationCandidate,
    LearningObservationIngestRequest,
)
from repositories.learning_observations import LearningObservationRepository

logger = StructuredLogger.get_logger("business-service")


class LearningObservationService:
    """Normalizes CE learning candidates and stores them as observations only."""

    def __init__(self, repository: LearningObservationRepository):
        self._repo = repository

    def record_observations(
        self, business_id: str, request: LearningObservationIngestRequest
    ) -> Dict[str, int]:
        """Persist observed candidates without changing KB or business policy."""
        if not business_id:
            return {"stored_count": 0, "duplicate_count": 0}
        documents = [
            self._document_for_candidate(business_id, request, candidate)
            for candidate in request.candidates
        ]
        if not documents:
            return {"stored_count": 0, "duplicate_count": 0}
        result = self._repo.upsert_many(documents)
        logger.info(
            "Learning observations recorded",
            business_id=business_id,
            stored_count=result.get("stored_count", 0),
            duplicate_count=result.get("duplicate_count", 0),
        )
        return result

    def _document_for_candidate(
        self,
        business_id: str,
        request: LearningObservationIngestRequest,
        candidate: LearningObservationCandidate,
    ) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        candidate_hash = self._candidate_hash(business_id, request, candidate)
        evidence = dict(candidate.evidence or {})
        evidence.setdefault("request_id", request.request_id)
        evidence.setdefault("trace_id", request.trace_id)
        evidence.setdefault("session_id", request.session_id)
        evidence.setdefault("conversation_id", request.conversation_id)
        evidence.setdefault("user_id", request.user_id)
        return {
            "observation_id": f"learn_{candidate_hash[:24]}",
            "business_id": business_id,
            "user_id": request.user_id,
            "session_id": request.session_id,
            "conversation_id": request.conversation_id,
            "request_id": request.request_id,
            "trace_id": request.trace_id,
            "source": request.source,
            "mode": "observe",
            "status": "observed",
            "scope": candidate.scope,
            "type": candidate.type,
            "text": candidate.text,
            "confidence": candidate.confidence,
            "source_type": candidate.source_type,
            "evidence": {key: value for key, value in evidence.items() if value not in (None, "", [])},
            "candidate_hash": candidate_hash,
            "created_at": now,
            "last_seen_at": now,
            "seen_count": 0,
        }

    @staticmethod
    def _candidate_hash(
        business_id: str,
        request: LearningObservationIngestRequest,
        candidate: LearningObservationCandidate,
    ) -> str:
        identity = "|".join(
            [
                business_id,
                request.user_id or "",
                request.session_id or "",
                request.request_id or "",
                candidate.scope,
                candidate.type,
                candidate.source_type,
                candidate.text.casefold(),
            ]
        )
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()
