"""Shared event-contract primitives.

The outbox stores facts, not commands. Each event should describe something
that already happened in the owning service transaction.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EventContractDefinition(BaseModel):
    """Catalog row for one versioned event type."""

    model_config = ConfigDict(frozen=True)

    event_type: str
    aggregate_type: str
    schema_version: int = Field(default=1, ge=1)
    payload_model: type[BaseModel]
    owner: str
    description: str


class EventEnvelope(BaseModel):
    """Normalized event shape passed from services into the outbox."""

    model_config = ConfigDict(frozen=True)

    event_type: str
    aggregate_type: str
    aggregate_id: str
    source: str
    idempotency_key: str
    schema_version: int = Field(default=1, ge=1)
    business_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


def contract_for(event_type: str) -> EventContractDefinition:
    """Return the registered contract for an event type, failing closed."""

    from contracts.events.catalog import EVENT_CONTRACTS

    try:
        return EVENT_CONTRACTS[event_type]
    except KeyError as exc:
        raise ValueError(f"Unregistered outbox event_type: {event_type}") from exc


def build_event_envelope(
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    source: str,
    idempotency_key: str,
    business_id: str | None = None,
    payload: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> EventEnvelope:
    """Validate and normalize a service event before it reaches persistence."""

    contract = contract_for(event_type)
    if aggregate_type != contract.aggregate_type:
        raise ValueError(
            f"Event {event_type} must use aggregate_type={contract.aggregate_type!r}, " f"got {aggregate_type!r}"
        )

    normalized_payload = contract.payload_model.model_validate(payload or {}).model_dump(
        mode="json",
        exclude_none=True,
    )
    return EventEnvelope(
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        business_id=business_id,
        source=source,
        idempotency_key=idempotency_key,
        schema_version=contract.schema_version,
        payload=normalized_payload,
        metadata=metadata or {},
    )
