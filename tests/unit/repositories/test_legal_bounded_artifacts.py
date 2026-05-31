from __future__ import annotations

from datetime import datetime, timedelta, timezone

from repositories.verticals.legal.matters.ai_extraction.extraction_repository import (
    LegalAIExtractionRunRepository,
)
from repositories.verticals.legal.readiness.readiness_repository import LegalReadinessPacketRepository
from tests.unit.support.fakes.mongo import FakeMongo, FakeMongoCollection


def test_readiness_repository_stores_one_active_packet_and_derives_source_map():
    now = datetime.now(timezone.utc)
    collection = FakeMongoCollection(
        rows=[
            _readiness_doc(
                packet_id="packet-old",
                generated_at=now,
                source_list=[{"source_ref": "matter:old"}],
            )
        ]
    )
    repository = LegalReadinessPacketRepository(
        FakeMongo(collection_name=LegalReadinessPacketRepository.COLLECTION_NAME, collection=collection)
    )

    response = repository.create(
        _readiness_doc(
            packet_id="packet-new",
            generated_at=now,
            source_list=[{"source_ref": "matter:new"}],
            include_duplicate_source_map=True,
        )
    )

    stored_new = next(row for row in collection.rows if row["packet_id"] == "packet-new")
    stored_old = next(row for row in collection.rows if row["packet_id"] == "packet-old")
    assert "source_map" not in stored_new
    assert response["source_map"] == response["source_list"]
    assert stored_new["is_active"] is True
    assert stored_new["expires_at"] is None
    assert stored_old["is_active"] is False
    assert stored_old["expires_at"] is not None


def test_readiness_repository_does_not_expire_newer_active_packet_from_late_old_create():
    now = datetime.now(timezone.utc)
    collection = FakeMongoCollection(
        rows=[
            _readiness_doc(
                packet_id="packet-newer",
                generated_at=now + timedelta(minutes=1),
                source_list=[{"source_ref": "matter:newer"}],
            )
        ]
    )
    repository = LegalReadinessPacketRepository(
        FakeMongo(collection_name=LegalReadinessPacketRepository.COLLECTION_NAME, collection=collection)
    )

    repository.create(
        _readiness_doc(
            packet_id="packet-late-old",
            generated_at=now,
            source_list=[{"source_ref": "matter:late-old"}],
        )
    )

    stored_newer = next(row for row in collection.rows if row["packet_id"] == "packet-newer")
    stored_late_old = next(row for row in collection.rows if row["packet_id"] == "packet-late-old")
    assert stored_newer["is_active"] is True
    assert "expires_at" not in stored_newer
    assert stored_late_old["is_active"] is False
    assert stored_late_old["expires_at"] is not None


def test_ai_extraction_terminal_runs_get_expiry_not_response_bloat():
    collection = FakeMongoCollection()
    repository = LegalAIExtractionRunRepository(
        FakeMongo(collection_name=LegalAIExtractionRunRepository.COLLECTION_NAME, collection=collection)
    )
    run, _created = repository.create_or_get(
        business_id="business-1",
        matter_id="matter-1",
        tool_slug="legal_obligation_extraction",
        document_ids=["doc-1"],
        idempotency_key="key-1",
        token_budget=5000,
    )

    completed = repository.mark_completed(
        business_id="business-1",
        run_id=run["run_id"],
        status="completed",
        actual_tokens=100,
        cost_units=1,
        candidates_produced=2,
        candidates_accepted=1,
        candidates_dismissed=1,
    )

    stored = collection.rows[0]
    assert stored["expires_at"] is not None
    assert "expires_at" not in completed


def _readiness_doc(
    *,
    packet_id: str,
    generated_at: datetime,
    source_list: list[dict],
    include_duplicate_source_map: bool = False,
) -> dict:
    doc = {
        "packet_id": packet_id,
        "business_id": "business-1",
        "matter_id": "matter-1",
        "is_active": True,
        "generated_at": generated_at,
        "generated_by": "user-1",
        "status": "completed",
        "sections": [],
        "source_list": source_list,
        "warnings": [],
        "staleness_warnings": [],
        "linked_document_ids": [],
        "timeline_event_ids": [],
        "obligation_ids": [],
        "change_signal_ids": [],
        "ai_sections": "not_included",
        "step_trace": [],
        "degradation_level": "none",
        "degraded_sections": [],
        "degraded_reason": None,
        "ai_sections_included": False,
        "model_metadata": {},
        "coverage_summary": None,
        "source_coverage": {},
        "missed_important_feedback": {},
        "latency_ms": 1,
        "created_at": generated_at,
    }
    if include_duplicate_source_map:
        doc["source_map"] = list(source_list)
    return doc
