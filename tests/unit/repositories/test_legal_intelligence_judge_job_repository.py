from repositories.verticals.legal.intelligence.legal_intelligence_judge_job_repository import (
    LegalIntelligenceJudgeJobRepository,
)
from tests.unit.support.fakes.mongo import FakeMongo, FakeMongoCollection


def _repo(rows=None):
    collection = FakeMongoCollection(rows=rows)
    mongo = FakeMongo(
        collection_name=LegalIntelligenceJudgeJobRepository.COLLECTION_NAME,
        collection=collection,
    )
    return LegalIntelligenceJudgeJobRepository(mongo), collection, mongo


def test_judge_job_dedupe_index_is_partial_for_legacy_rows_without_key():
    repo, collection, mongo = _repo()

    repo.find_by_id(job_id="missing")

    ensure_call = next(call for call in mongo.calls if call[0] == "ensure_collection_exists")
    ensured_indexes = ensure_call[2]
    assert not any(index["keys"] == [("judge_dedupe_key", 1)] for index in ensured_indexes)

    index_call = next(
        call
        for call in collection.calls
        if call[0] == "create_index" and call[1][0] == [("judge_dedupe_key", 1)]
    )
    assert index_call[2]["unique"] is True
    assert index_call[2]["partialFilterExpression"] == {"judge_dedupe_key": {"$type": "string"}}


def test_create_or_reuse_honors_legacy_active_job_without_dedupe_key():
    repo, _collection, _mongo = _repo(
        rows=[
            {
                "job_id": "legacy-job",
                "summary_id": "summary-1",
                "status": "pending",
                "business_id": "business-1",
                "matter_id": "matter-1",
            }
        ]
    )

    job, created = repo.create_or_reuse(
        business_id="business-1",
        matter_id="matter-1",
        summary_id="summary-1",
        observation_id=None,
        generation_mode="delta_aware_refresh",
        research_policy="reuse_existing",
        source_packet_hash="hash-1",
        judge_packet={},
    )

    assert created is False
    assert job["job_id"] == "legacy-job"


def test_terminal_judge_jobs_expire_and_hard_delete_by_matter():
    repo, collection, _mongo = _repo()
    job, _created = repo.create_or_reuse(
        business_id="business-1",
        matter_id="matter-1",
        summary_id="summary-1",
        observation_id="observation-1",
        generation_mode="initial",
        research_policy="bounded_research",
        source_packet_hash="hash-1",
        judge_packet={},
    )

    completed = repo.mark_completed(job_id=job["job_id"])

    assert completed["status"] == "completed"
    assert completed["expires_at"] is not None
    assert repo.hard_delete_by_matter("business-1", "matter-1") == 1
    assert collection.rows == []
