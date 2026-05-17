"""Custom-tool event payload contracts."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class _CustomToolPayloadBase(BaseModel):
    """Shared payload guard for events about one business-owned custom tool."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    tool_id: str = Field(min_length=1)


class CustomToolPublishedPayloadV1(_CustomToolPayloadBase):
    """Payload for `custom_tool.published`."""

    vertical: str | None = None
    draft_id: str | None = None


class CustomToolUpdatedPayloadV1(_CustomToolPayloadBase):
    """Payload for `custom_tool.updated`."""

    vertical: str | None = None
    draft_id: str | None = None


class CustomToolDeletedPayloadV1(_CustomToolPayloadBase):
    """Payload for `custom_tool.deleted`."""


class CustomToolToggledPayloadV1(_CustomToolPayloadBase):
    """Payload for `custom_tool.toggled`."""

    enabled: bool
