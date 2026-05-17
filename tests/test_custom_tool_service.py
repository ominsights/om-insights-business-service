from datetime import datetime, timezone

import httpx
import pytest

from adapters.mcp_server_adapter import McpServerAdapter
from services.tools.custom_tool_service import CustomToolService


def _valid_payload() -> dict:
    return {
        "name": "Incident Timeline Builder",
        "short_description": "Builds a clear chronological event timeline.",
        "description": "Creates a structured chronological timeline from the user's uploaded business documents.",
        "category": "analysis",
        "tags": ["timeline", "events"],
        "usage_examples": [
            "Summarize the order of events in this case.",
            "Create a timeline from the uploaded incident packet.",
        ],
        "selection_hint": "Use when the user asks for event order, sequence, chronology, or timeline extraction.",
        "user_instruction": (
            "Extract dated and implied events, sort them chronologically, " "and separate facts from assumptions."
        ),
        "similar_tools_note": "This differs from generic document summary by focusing only on event sequence.",
        "output_format_hint": "bullet_points",
        "success_criteria": "Answer includes ordered dates, events, involved parties, and uncertainty notes.",
        "use_document_context": True,
    }


class FakeSettings:
    mcp_server_url = "http://localhost:8001"

    custom_tool_limit_free = 3
    custom_tool_limit_pro = 5
    custom_tool_limit_enterprise = None


class FakeToolRepo:
    def __init__(self):
        self.docs = {}

    def find_custom_by_id_and_business(self, tool_id, business_id):
        doc = self.docs.get(tool_id)
        if doc and doc.get("business_id") == business_id and doc.get("created_by") != "system":
            return dict(doc)
        return None

    def find_by_id_and_business(self, tool_id, business_id):
        doc = self.docs.get(tool_id)
        if doc and doc.get("business_id") == business_id:
            return dict(doc)
        return None

    def find_by_business(self, business_id):
        return [dict(doc) for doc in self.docs.values() if doc.get("business_id") == business_id]

    def count_by_business(self, business_id):
        return len(self.find_by_business(business_id))

    def exists(self, tool_id):
        return tool_id in self.docs

    def insert(self, doc):
        if doc["_id"] in self.docs:
            raise AssertionError("duplicate insert should not happen in idempotent publish")
        self.docs[doc["_id"]] = dict(doc)

    def update_fields(self, tool_id, fields, business_id=None):
        doc = self.docs.get(tool_id)
        if not doc:
            return
        if business_id and doc.get("business_id") != business_id:
            return
        doc.update(fields)

    def delete_custom(self, tool_id, business_id):
        doc = self.docs.get(tool_id)
        if doc and doc.get("business_id") == business_id and doc.get("created_by") != "system":
            del self.docs[tool_id]
            return True
        return False


class FakeDraftRepo:
    def __init__(self, draft):
        self.docs = {draft["_id"]: dict(draft)}

    def insert(self, doc):
        self.docs[doc["_id"]] = dict(doc)

    def find_by_business(self, business_id):
        return [dict(doc) for doc in self.docs.values() if doc.get("business_id") == business_id]

    def find_by_id_and_business(self, draft_id, business_id):
        doc = self.docs.get(draft_id)
        if doc and doc.get("business_id") == business_id:
            return dict(doc)
        return None

    def update_fields(self, draft_id, business_id, fields):
        doc = self.docs.get(draft_id)
        if not doc or doc.get("business_id") != business_id:
            return False
        doc.update(fields)
        return True

    def delete(self, draft_id, business_id):
        doc = self.docs.get(draft_id)
        if doc and doc.get("business_id") == business_id:
            del self.docs[draft_id]
            return True
        return False


class FakeOutbox:
    def __init__(self):
        self.events = []

    def record_event(self, **kwargs):
        self.events.append(kwargs)
        return f"event_{len(self.events)}"


def _service_with_draft():
    draft = {
        "_id": "draft_1",
        "business_id": "biz_1",
        "user_id": "user_1",
        "source_tool_id": None,
        "payload": _valid_payload(),
        "validation": {},
        "status": "draft",
        "published_tool_id": None,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
        "published_at": None,
    }
    repo = FakeToolRepo()
    draft_repo = FakeDraftRepo(draft)
    service = CustomToolService(repo=repo, draft_repo=draft_repo, settings=FakeSettings())
    return service, repo, draft_repo


def _service_with_outbox():
    service, repo, draft_repo = _service_with_draft()
    outbox = FakeOutbox()
    service._outbox_service = outbox
    return service, repo, draft_repo, outbox


def test_publish_draft_is_idempotent_for_retries(monkeypatch):
    service, repo, draft_repo = _service_with_draft()
    invalidations = []
    monkeypatch.setattr(
        service,
        "_invalidate_mcp_cache",
        lambda business_id, *, tool_id=None, action="custom_tool_change": invalidations.append(
            (business_id, tool_id, action)
        ),
    )

    first = service.publish_draft("draft_1", "biz_1", "user_1", "all", "starter")
    second = service.publish_draft("draft_1", "biz_1", "user_1", "all", "starter")

    assert first["tool_id"] == second["tool_id"]
    assert first["version"] == "1.0.0"
    assert repo.count_by_business("biz_1") == 1
    assert draft_repo.docs["draft_1"]["status"] == "published"
    assert len(invalidations) == 1


def test_publish_draft_records_custom_tool_outbox_once_on_replay(monkeypatch):
    service, _repo, _draft_repo, outbox = _service_with_outbox()
    monkeypatch.setattr(
        service,
        "_invalidate_mcp_cache",
        lambda business_id, *, tool_id=None, action="custom_tool_change": None,
    )

    first = service.publish_draft("draft_1", "biz_1", "user_1", "all", "starter")
    replay = service.publish_draft("draft_1", "biz_1", "user_1", "all", "starter")

    assert first["tool_id"] == replay["tool_id"]
    assert len(outbox.events) == 1
    assert outbox.events[0]["event_type"] == "custom_tool.published"
    assert outbox.events[0]["business_id"] == "biz_1"
    assert outbox.events[0]["aggregate_id"] == first["tool_id"]


def test_plan_disabled_tool_requires_explicit_plan_slot_approval(monkeypatch):
    service, repo, _ = _service_with_draft()
    repo.docs["tool_1"] = {
        "_id": "tool_1",
        "business_id": "biz_1",
        "created_by": "user",
        "enabled": False,
        "disabled_by_plan": True,
        "implementation": {"type": "template", "system_prompt": "Use the uploaded business documents."},
        **_valid_payload(),
    }
    monkeypatch.setattr(
        service,
        "_invalidate_mcp_cache",
        lambda business_id, *, tool_id=None, action="custom_tool_change": None,
    )

    with pytest.raises(PermissionError):
        service.toggle_tool("tool_1", "biz_1")

    enabled = service.toggle_tool("tool_1", "biz_1", allow_plan_disabled_enable=True)

    assert enabled["enabled"] is True
    assert enabled["disabled_by_plan"] is False


def test_update_tool_preserves_document_context_when_field_omitted(monkeypatch):
    service, repo, _ = _service_with_draft()
    monkeypatch.setattr(
        service,
        "_invalidate_mcp_cache",
        lambda business_id, *, tool_id=None, action="custom_tool_change": None,
    )
    created = service.create_tool("biz_1", "user_1", "all", _valid_payload(), "starter")

    updated = service.update_tool(
        created["tool_id"],
        "biz_1",
        {"short_description": "Builds an updated chronological event timeline."},
        vertical="all",
    )

    stored = repo.docs[created["tool_id"]]
    assert updated["use_document_context"] is True
    assert stored["use_document_context"] is True
    assert "evidence_chunks" in stored["requires"]


def test_mcp_cache_invalidation_retries_and_logs_context(monkeypatch):
    adapter = McpServerAdapter(FakeSettings())
    calls = []
    warnings = []

    class OkResponse:
        def raise_for_status(self):
            return None

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        if len(calls) == 1:
            raise httpx.ConnectError("temporary MCP outage")
        return OkResponse()

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr("adapters.mcp_server_adapter.time.sleep", lambda _seconds: None)
    monkeypatch.setattr(
        "adapters.mcp_server_adapter.logger.warning",
        lambda message, **kwargs: warnings.append((message, kwargs)),
    )

    assert adapter.invalidate_tool_cache("biz_1", tool_id="tool_1", action="publish_draft") is True

    assert len(calls) == 2
    assert warnings == []


def test_mcp_cache_invalidation_logs_tool_context_after_retry_exhaustion(monkeypatch):
    adapter = McpServerAdapter(FakeSettings())
    warnings = []

    def failing_post(*_args, **_kwargs):
        raise httpx.ConnectError("MCP still unavailable")

    monkeypatch.setattr(httpx, "post", failing_post)
    monkeypatch.setattr("adapters.mcp_server_adapter.time.sleep", lambda _seconds: None)
    monkeypatch.setattr(
        "adapters.mcp_server_adapter.logger.warning",
        lambda message, **kwargs: warnings.append((message, kwargs)),
    )

    assert adapter.invalidate_tool_cache("biz_1", tool_id="tool_1", action="toggle_tool") is False

    assert len(warnings) == 1
    assert warnings[0][0] == "MCP cache invalidation failed after retries"
    assert warnings[0][1]["business_id"] == "biz_1"
    assert warnings[0][1]["tool_id"] == "tool_1"
    assert warnings[0][1]["action"] == "toggle_tool"
    assert warnings[0][1]["attempts"] == 2
    assert warnings[0][1]["error_type"] == "ConnectError"
