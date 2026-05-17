"""Versioned outbox event contracts.

Business Service is still a modular monolith, but services already stage facts
that future services will consume. These contracts define that vocabulary now
without introducing a relay, broker, or distributed runtime too early.

Use this package when emitting an outbox event. Add a payload model and catalog
entry before adding a new `event_type` string to service code.
"""

from contracts.events.base import EventContractDefinition, EventEnvelope, build_event_envelope, contract_for
from contracts.events.catalog import EVENT_CONTRACTS

__all__ = [
    "EVENT_CONTRACTS",
    "EventContractDefinition",
    "EventEnvelope",
    "build_event_envelope",
    "contract_for",
]
