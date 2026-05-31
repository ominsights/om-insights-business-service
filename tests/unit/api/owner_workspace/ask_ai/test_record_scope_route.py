import pytest
from pydantic import ValidationError

from models.ask_ai.schemas import AskAiRequest
from services.ask_ai.record_scope import _append_record_scope_metadata


def test_browser_request_rejects_legacy_scope_selectors():
    for field, value in (
        ("matter_id", "matter-a"),
        ("project_id", "project-a"),
        ("record_scope", {"domain": "legal", "kind": "matter", "id": "matter-a"}),
        ("active_tools", ["document_search"]),
        ("document_filenames", ["Agreement.pdf"]),
        ("filters", {"document_id": "doc-1"}),
        ("metadata", {"workspace_search_intent": True}),
    ):
        with pytest.raises(ValidationError):
            AskAiRequest(query="What did the last order say?", **{field: value})


def test_browser_request_rejects_client_owned_identity_and_plan_fields():
    for field in ("business_id", "user_id", "domain", "tier"):
        with pytest.raises(ValidationError):
            AskAiRequest(query="hello", **{field: "client-supplied"})


def test_browser_request_rejects_client_supplied_record_context():
    with pytest.raises(ValidationError):
        AskAiRequest(
            query="Who is respondent 2?",
            record_context={"source_blocks": []},
        )


def test_record_scope_metadata_is_preserved_in_structured_data():
    payload = {
        "success": True,
        "data": {
            "response": "Answer",
            "structured_data": {"existing": True},
            "context_strategy": {"actual": {"scope_mode": "record"}},
        },
    }

    _append_record_scope_metadata(
        payload,
        {"kind": "matter", "linked_document_count": 2},
        effective_session_id="session_opaque",
    )

    assert payload["data"]["structured_data"]["existing"] is True
    assert payload["data"]["structured_data"]["record_scope"] == {"kind": "matter", "linked_document_count": 2}
    assert payload["data"]["structured_data"]["effective_session_id"] == "session_opaque"
    assert payload["data"]["context_strategy"]["actual"]["effective_session_id"] == "session_opaque"
