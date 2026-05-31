from types import SimpleNamespace

from models.ask_ai.schemas import AskAiRequest
from services.ask_ai.persistence import _persist_successful_query_turn
from tests.unit.support.fakes.ask_ai import RecordingChatSessionService


def test_query_persistence_keeps_main_selected_document_chat_in_sidebar():
    chat_service = RecordingChatSessionService()
    request = AskAiRequest(
        query="Summarize this document",
        session_id="session_main",
        selected_context={
            "action": "replace",
            "mode": "documents",
            "documents": {"ids": ["doc-1"]},
            "origin": "ask_ai_picker",
        },
    )

    _persist_successful_query_turn(
        dependencies=SimpleNamespace(chat_session_service=chat_service),
        request=request,
        ce_body={
            "session_id": "session_main",
            "request_id": "req-1",
            "active_tools": ["document_search"],
            "filters": {"document_ids": ["doc-1"]},
        },
        payload={"data": {"response": "Done.", "active_context": {"mode": "documents", "revision": 1}}},
        business_id="biz_1",
        user_id="user_1",
    )

    assert chat_service.calls[0]["document_id"] is None
    assert chat_service.calls[0]["surface"] == "ask_ai"


def test_query_persistence_marks_document_modal_sessions_only_for_document_chat_origin():
    chat_service = RecordingChatSessionService()
    request = AskAiRequest(
        query="Summarize this document",
        session_id="session_doc",
        selected_context={
            "action": "replace",
            "mode": "documents",
            "documents": {"ids": ["doc-1"]},
            "origin": "document_chat",
        },
    )

    _persist_successful_query_turn(
        dependencies=SimpleNamespace(chat_session_service=chat_service),
        request=request,
        ce_body={
            "session_id": "session_doc",
            "request_id": "req-1",
            "active_tools": ["document_search"],
            "filters": {"document_ids": ["doc-1"]},
        },
        payload={"data": {"response": "Done.", "active_context": {"mode": "documents", "revision": 1}}},
        business_id="biz_1",
        user_id="user_1",
    )

    assert chat_service.calls[0]["document_id"] == "doc-1"
    assert chat_service.calls[0]["surface"] == "document_chat"
