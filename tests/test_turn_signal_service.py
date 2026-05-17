from models.turn_signals import TurnSignalRequest
from services.chat_sessions.turn_signal_service import TurnSignalService


class DummyTurnSignalRepo:
    def __init__(self):
        self.docs = []

    def insert(self, doc):
        self.docs.append(doc)


class DummyKBRepo:
    def __init__(self):
        self.calls = []

    def bulk_increment_usage(self, entry_ids):
        self.calls.append(list(entry_ids))


def test_turn_signal_service_persists_event_and_increments_kb_usage():
    repo = DummyTurnSignalRepo()
    kb_repo = DummyKBRepo()
    service = TurnSignalService(repo=repo, kb_repo=kb_repo)
    request = TurnSignalRequest(
        request_id="req-1",
        session_id="sess-1",
        kb_entry_ids=["kb-1", "kb-2"],
        tools_selected=["document_search"],
        persistence_status="partial",
    )

    result = service.track_turn("biz-1", request)

    assert result["ingested"] is True
    assert result["kb_usage_incremented"] is True
    assert repo.docs[0]["business_id"] == "biz-1"
    assert repo.docs[0]["kb_entry_ids"] == ["kb-1", "kb-2"]
    assert kb_repo.calls == [["kb-1", "kb-2"]]
