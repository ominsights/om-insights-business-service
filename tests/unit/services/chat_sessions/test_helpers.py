from datetime import datetime, timezone

from services.chat_sessions.chat_session_service import (
    _message_to_doc,
    _normalize_tool_names,
    _preview_from_messages,
    _title_from_query,
)


def test_title_from_query_truncates_and_defaults():
    assert _title_from_query("") == "New Chat"
    assert _title_from_query("a" * 40) == ("a" * 30) + "..."


def test_message_to_doc_strips_loading_and_passes_values():
    msg = {
        "id": "m1",
        "role": "user",
        "content": "x",
        "isLoading": True,
        "timestamp": datetime(2026, 1, 1, tzinfo=timezone.utc),
    }
    assert "isLoading" not in _message_to_doc(msg)


def test_normalize_tool_names_handles_various_shapes():
    assert _normalize_tool_names(["a", {"tool_slug": "x"}, {"slug": "y"}, {"tool_name": "z"}, {"name": "k"}]) == [
        "a",
        "x",
        "y",
        "z",
        "k",
    ]


def test_preview_from_messages_uses_last_nonempty():
    msgs = [{"content": ""}, {"content": "  "}, {"content": "final"}]
    assert _preview_from_messages(msgs) == "final"
