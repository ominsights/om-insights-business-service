from __future__ import annotations

from datetime import datetime, timezone

import pytest

from repositories.verticals.legal.matters.summary.matter_ai_summary_repository import (
    LegalMatterAISummaryRepository,
)
from tests.unit.fakes.mongo import FakeMongo, FakeMongoCollection


def test_ai_summary_repository_read_normalizes_missing_source_hash():
    now = datetime.now(timezone.utc)
    collection = FakeMongoCollection(
        rows=[
            {
                "_id": "summary-1",
                "summary_id": "summary-1",
                "business_id": "business-1",
                "matter_id": "matter-1",
                "summary_input_hash": "legacy-input-hash",
                "idempotency_key": "matter_ai_summary:matter-1:legacy-input-hash",
                "status": "completed",
                "summary_sections": {},
                "research_results": {},
                "warnings": [],
                "model_metadata": {},
                "generated_by": "user-1",
                "created_at": now,
                "updated_at": now,
                "completed_at": now,
            }
        ]
    )
    repository = LegalMatterAISummaryRepository(
        FakeMongo(collection_name=LegalMatterAISummaryRepository.COLLECTION_NAME, collection=collection)
    )

    summary = repository.find_latest_completed(business_id="business-1", matter_id="matter-1")

    assert summary is not None
    assert summary["summary_source_hash"] == "legacy-input-hash"
    assert summary["summary_input_hash"] == "legacy-input-hash"


@pytest.mark.parametrize("refresh_reason", ["manual_initial_retry", "court_refresh"])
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
