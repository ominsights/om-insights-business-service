from __future__ import annotations

import pytest
from pydantic import ValidationError

from repositories.verticals.legal.matters.summary.matter_ai_summary_repository import (
    LegalMatterAISummaryRepository,
)
from tests.unit.support.fakes.mongo import FakeMongo, FakeMongoCollection


def test_ai_summary_repository_requires_current_source_hash_contract():
    collection = FakeMongoCollection(
        rows=[
            {
                "_id": "summary-1",
                "summary_id": "summary-1",
                "business_id": "business-1",
                "matter_id": "matter-1",
                "summary_input_hash": "missing-source-hash",
                "idempotency_key": "matter_ai_summary:matter-1:missing-source-hash",
                "status": "completed",
                "summary_sections": {},
                "research_results": {},
                "warnings": [],
                "model_metadata": {},
                "generated_by": "user-1",
                "created_at": "2026-05-30T00:00:00Z",
                "updated_at": "2026-05-30T00:00:00Z",
                "completed_at": "2026-05-30T00:00:00Z",
            }
        ]
    )
    repository = LegalMatterAISummaryRepository(
        FakeMongo(collection_name=LegalMatterAISummaryRepository.COLLECTION_NAME, collection=collection)
    )

    with pytest.raises(ValidationError):
        repository.find_latest_completed(business_id="business-1", matter_id="matter-1")


@pytest.mark.parametrize("refresh_reason", ["manual_initial_retry", "manual_refresh"])
def test_ai_summary_repository_accepts_service_emitted_refresh_reasons(refresh_reason: str):
    collection = FakeMongoCollection()
    repository = LegalMatterAISummaryRepository(
        FakeMongo(collection_name=LegalMatterAISummaryRepository.COLLECTION_NAME, collection=collection)
    )

    summary, created = repository.create_or_get_pending(
        business_id="business-1",
        matter_id=f"matter-{refresh_reason}",
        source_snapshot_id="snapshot-1",
        summary_source_hash=f"source-hash-{refresh_reason}",
        generated_by="user-1",
        refresh_reason=refresh_reason,
    )

    assert created is True
    assert summary["refresh_reason"] == refresh_reason
