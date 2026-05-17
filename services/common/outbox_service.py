"""Application-facing outbox service.

Services call this after committing their own state when a fact will matter to
another future service. It deliberately does not publish to AWS yet; it records
the durable intent so the later relay can be added without changing business
logic again.
"""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

from contracts.events import build_event_envelope
from repositories.common import OutboxEventRepository

logger = StructuredLogger.get_logger("business-service.outbox")


class OutboxService:
    """Small facade for idempotent event staging."""

    def __init__(self, repository: OutboxEventRepository):
        self._repository = repository

    def record_event(
        self,
        *,
        event_type: str,
        aggregate_type: str,
        aggregate_id: str,
        source: str,
        idempotency_key: str,
        business_id: str | None = None,
        payload: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Validate, record one pending event, and return its outbox id."""

        envelope = build_event_envelope(
            event_type=event_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            business_id=business_id,
            source=source,
            idempotency_key=idempotency_key,
            payload=payload,
            metadata=metadata,
        )
        event = self._repository.enqueue(
            event_type=envelope.event_type,
            aggregate_type=envelope.aggregate_type,
            aggregate_id=envelope.aggregate_id,
            business_id=envelope.business_id,
            source=envelope.source,
            idempotency_key=envelope.idempotency_key,
            schema_version=envelope.schema_version,
            payload=envelope.payload,
            metadata=envelope.metadata,
        )
        event_id = str(event.get("_id") or "")
        logger.info(
            "Outbox event recorded",
            event_id=event_id,
            event_type=event_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            business_id=business_id,
        )
        return event_id
