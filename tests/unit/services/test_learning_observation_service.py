from models.learning_observations import (
    LearningObservationCandidate,
    LearningObservationIngestRequest,
)
from services.learning_observations import LearningObservationService


class _Repository:
    def __init__(self):
        self.documents = []

    def upsert_many(self, documents):
        self.documents = list(documents)
        return {"stored_count": len(self.documents), "duplicate_count": 0}


def test_learning_observation_service_stores_observed_candidates_without_kb_mutation():
    repo = _Repository()
    service = LearningObservationService(repo)
    request = LearningObservationIngestRequest(
        request_id="req-1",
        trace_id="trace-1",
        session_id="sess-1",
        conversation_id="conv-1",
        user_id="user-1",
        candidates=[
            LearningObservationCandidate(
                scope="user",
                type="preference",
                text="User prefers concise bullet summaries.",
                confidence=0.88,
                source_type="user_explicit",
                evidence={"request_id": "req-1", "ignored": "not persisted"},
            )
        ],
    )

    result = service.record_observations("biz-1", request)

    assert result == {"stored_count": 1, "duplicate_count": 0}
    stored = repo.documents[0]
    assert stored["business_id"] == "biz-1"
    assert stored["user_id"] == "user-1"
    assert stored["status"] == "observed"
    assert stored["mode"] == "observe"
    assert stored["source"] == "context_engine.post_turn_learning"
    assert stored["type"] == "preference"
    assert stored["evidence"] == {
        "request_id": "req-1",
        "trace_id": "trace-1",
        "session_id": "sess-1",
        "conversation_id": "conv-1",
        "user_id": "user-1",
    }
    assert "entry_id" not in stored
    assert "knowledge_base" not in stored


def test_learning_observation_request_deduplicates_same_candidate_in_one_turn():
    request = LearningObservationIngestRequest(
        candidates=[
            LearningObservationCandidate(
                scope="session",
                type="open_task",
                text="Follow up on the signed agreement.",
                confidence=0.7,
                source_type="user_explicit",
            ),
            LearningObservationCandidate(
                scope="session",
                type="open_task",
                text="Follow up on the signed agreement.",
                confidence=0.9,
                source_type="user_explicit",
            ),
        ]
    )

    assert len(request.candidates) == 1


def test_learning_observation_evidence_is_bounded_before_storage():
    candidate = LearningObservationCandidate(
        scope="session",
        type="durable_fact",
        text="Acme Agreement requires 90 days written notice.",
        confidence=0.9,
        source_type="tool_evidence",
        evidence={
            "request_id": "req-1" + ("x" * 500),
            "document_ids": [f"doc-{index}-" + ("d" * 500) for index in range(30)],
            "source_refs": [f"clause-{index}-" + ("s" * 500) for index in range(30)],
            "unexpected_large_blob": "drop me",
        },
    )

    assert len(candidate.evidence["request_id"]) == 240
    assert len(candidate.evidence["document_ids"]) == 20
    assert all(len(item) <= 240 for item in candidate.evidence["document_ids"])
    assert len(candidate.evidence["source_refs"]) == 20
    assert "unexpected_large_blob" not in candidate.evidence
