"""Event catalog for outbox payloads.

Add to this file only when a future service or relay should be able to depend
on the event. Local-only side effects should stay as service method calls.
"""

from __future__ import annotations

from contracts.events.base import EventContractDefinition
from contracts.events.tools import (
    CustomToolDeletedPayloadV1,
    CustomToolPublishedPayloadV1,
    CustomToolToggledPayloadV1,
    CustomToolUpdatedPayloadV1,
)

_CUSTOM_TOOL_OWNER = "tools"

_EVENT_DEFINITIONS = (
    EventContractDefinition(
        event_type="custom_tool.published",
        aggregate_type="custom_tool",
        payload_model=CustomToolPublishedPayloadV1,
        owner=_CUSTOM_TOOL_OWNER,
        description="A business-owned custom tool became available to MCP.",
    ),
    EventContractDefinition(
        event_type="custom_tool.updated",
        aggregate_type="custom_tool",
        payload_model=CustomToolUpdatedPayloadV1,
        owner=_CUSTOM_TOOL_OWNER,
        description="A published custom tool changed and MCP should refresh it.",
    ),
    EventContractDefinition(
        event_type="custom_tool.deleted",
        aggregate_type="custom_tool",
        payload_model=CustomToolDeletedPayloadV1,
        owner=_CUSTOM_TOOL_OWNER,
        description="A published custom tool was removed for a business.",
    ),
    EventContractDefinition(
        event_type="custom_tool.toggled",
        aggregate_type="custom_tool",
        payload_model=CustomToolToggledPayloadV1,
        owner=_CUSTOM_TOOL_OWNER,
        description="A published custom tool was enabled or disabled.",
    ),
)

EVENT_CONTRACTS: dict[str, EventContractDefinition] = {
    definition.event_type: definition for definition in _EVENT_DEFINITIONS
}

if len(EVENT_CONTRACTS) != len(_EVENT_DEFINITIONS):
    raise RuntimeError("Duplicate event_type registered in outbox event catalog")
