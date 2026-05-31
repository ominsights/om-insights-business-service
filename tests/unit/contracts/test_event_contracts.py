from __future__ import annotations

import pytest
from pydantic import ValidationError

from contracts.events import EVENT_CONTRACTS, build_event_envelope
from services.common.outbox_service import OutboxService


class FakeOutboxRepository:
    def __init__(self):
        self.rows: list[dict] = []

    def enqueue(self, **kwargs):
        row = {"_id": "outbox_1", **kwargs}
        self.rows.append(row)
        return row


def test_event_catalog_has_unique_known_custom_tool_events():
    assert set(EVENT_CONTRACTS) == {
        "custom_tool.published",
        "custom_tool.updated",
        "custom_tool.deleted",
        "custom_tool.toggled",
    }


def test_event_catalog_entries_are_complete_and_payloads_are_closed():
    seen: set[str] = set()
    for event_type, contract in EVENT_CONTRACTS.items():
        assert event_type == contract.event_type
        assert event_type not in seen
        seen.add(event_type)
        assert contract.owner.strip()
        assert contract.aggregate_type.strip()
        assert contract.payload_model is not None
        assert contract.payload_model.model_config.get("extra") == "forbid"


def test_build_event_envelope_validates_and_normalizes_payload():
    event = build_event_envelope(
        event_type="custom_tool.published",
        aggregate_type="custom_tool",
        aggregate_id="custom_biz_1_research",
        business_id="biz_1",
        source="custom_tool_publish_draft",
        idempotency_key="draft_1:publish",
        payload={"tool_id": "custom_biz_1_research", "vertical": None, "draft_id": "draft_1"},
    )

    assert event.schema_version == 1
    assert event.payload == {"tool_id": "custom_biz_1_research", "draft_id": "draft_1"}


def test_unknown_event_type_fails_closed():
    with pytest.raises(ValueError, match="Unregistered outbox event_type"):
        build_event_envelope(
            event_type="document.uploaded",
            aggregate_type="document",
            aggregate_id="doc_1",
            source="test",
            idempotency_key="doc_1:uploaded",
            payload={"document_id": "doc_1"},
        )


def test_event_payload_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        build_event_envelope(
            event_type="custom_tool.deleted",
            aggregate_type="custom_tool",
            aggregate_id="custom_biz_1_research",
            source="custom_tool_delete",
            idempotency_key="custom_biz_1_research:delete",
            payload={"tool_id": "custom_biz_1_research", "accidental_field": True},
        )


def test_custom_tool_updated_event_allows_draft_source_metadata():
    event = build_event_envelope(
        event_type="custom_tool.updated",
        aggregate_type="custom_tool",
        aggregate_id="custom_biz_1_research",
        source="custom_tool_publish_draft",
        idempotency_key="draft_1:custom_biz_1_research:update",
        payload={"tool_id": "custom_biz_1_research", "draft_id": "draft_1", "vertical": "legal"},
    )

    assert event.payload == {
        "tool_id": "custom_biz_1_research",
        "vertical": "legal",
        "draft_id": "draft_1",
    }


def test_outbox_service_records_schema_version_and_normalized_payload():
    repository = FakeOutboxRepository()
    service = OutboxService(repository)

    event_id = service.record_event(
        event_type="custom_tool.toggled",
        aggregate_type="custom_tool",
        aggregate_id="custom_biz_1_research",
        business_id="biz_1",
        source="custom_tool_toggle",
        idempotency_key="custom_biz_1_research:toggle:true",
        payload={"tool_id": "custom_biz_1_research", "enabled": True},
    )

    assert event_id == "outbox_1"
    assert repository.rows[0]["schema_version"] == 1
    assert repository.rows[0]["payload"] == {"tool_id": "custom_biz_1_research", "enabled": True}
