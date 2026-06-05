from __future__ import annotations

from datetime import datetime, timedelta, timezone

from repositories.verticals.legal.matters.ai_extraction.extraction_repository import (
    LegalAIExtractionRunRepository,
)
from repositories.verticals.legal.matters.timeline.action_ledger_repository import (
    LegalActionLedgerRepository,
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

    repository.mark_started(business_id="business-1", run_id=run["run_id"])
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


def test_ai_extraction_terminal_obligation_review_run_is_not_mutated_by_late_messages():
    collection = FakeMongoCollection()
    repository = LegalAIExtractionRunRepository(
        FakeMongo(collection_name=LegalAIExtractionRunRepository.COLLECTION_NAME, collection=collection)
    )
    run, _created = repository.create_or_get_matter_source_run(
        business_id="business-1",
        matter_id="matter-1",
        tool_slug="legal_matter_obligation_extraction",
        workflow_kind="legal_matter_obligation_review",
        source_scope_key="source-scope-1",
        source_packet_hash="packet-hash-1",
        source_manifest={"sources": [{"source_ref": "matter:matter-1"}]},
        covered_manifest={"sources": [{"source_ref": "matter:matter-1"}]},
        source_coverage={"covered_source_count": 1},
        document_ids=[],
        idempotency_key="obligation-review-key-1",
        token_budget=8000,
    )

    repository.mark_queued(business_id="business-1", run_id=run["run_id"])
    repository.mark_started(business_id="business-1", run_id=run["run_id"])
    completed = repository.mark_obligation_review_completed(
        business_id="business-1",
        run_id=run["run_id"],
        status="completed",
        actual_tokens=123,
        candidates_produced=1,
        candidates_created=1,
        candidates_updated=0,
        candidates_linked_to_existing=0,
        candidates_downgraded=0,
        candidates_rejected=0,
    )

    late_failure = repository.mark_failed(
        business_id="business-1",
        run_id=run["run_id"],
        degraded_reason="late poison message",
    )
    late_completion = repository.mark_obligation_review_completed(
        business_id="business-1",
        run_id=run["run_id"],
        status="partial",
        actual_tokens=999,
        candidates_produced=9,
        candidates_created=9,
        candidates_updated=0,
        candidates_linked_to_existing=0,
        candidates_downgraded=0,
        candidates_rejected=0,
        degraded_reason="late completion overwrite",
    )
    stored = collection.rows[0]

    assert completed["status"] == "completed"
    assert late_failure["status"] == "completed"
    assert late_completion["status"] == "completed"
    assert stored["status"] == "completed"
    assert stored["actual_tokens"] == 123
    assert stored["candidates_created"] == 1
    assert stored["degraded_reason"] is None


def test_ai_extraction_obligation_review_completion_requires_started_claim():
    collection = FakeMongoCollection()
    repository = LegalAIExtractionRunRepository(
        FakeMongo(collection_name=LegalAIExtractionRunRepository.COLLECTION_NAME, collection=collection)
    )
    run, _created = repository.create_or_get_matter_source_run(
        business_id="business-1",
        matter_id="matter-1",
        tool_slug="legal_matter_obligation_extraction",
        workflow_kind="legal_matter_obligation_review",
        source_scope_key="source-scope-1",
        source_packet_hash="packet-hash-1",
        source_manifest={"sources": [{"source_ref": "matter:matter-1"}]},
        covered_manifest={"sources": [{"source_ref": "matter:matter-1"}]},
        source_coverage={"covered_source_count": 1},
        document_ids=[],
        idempotency_key="obligation-review-key-2",
        token_budget=8000,
    )

    repository.mark_queued(business_id="business-1", run_id=run["run_id"])
    skipped = repository.mark_obligation_review_completed(
        business_id="business-1",
        run_id=run["run_id"],
        status="completed",
        actual_tokens=123,
        candidates_produced=1,
        candidates_created=1,
        candidates_updated=0,
        candidates_linked_to_existing=0,
        candidates_downgraded=0,
        candidates_rejected=0,
    )

    assert skipped["status"] == "queued"
    assert collection.rows[0]["status"] == "queued"
    assert collection.rows[0]["actual_tokens"] is None


def test_ai_extraction_completed_run_can_be_intentionally_superseded():
    collection = FakeMongoCollection()
    repository = LegalAIExtractionRunRepository(
        FakeMongo(collection_name=LegalAIExtractionRunRepository.COLLECTION_NAME, collection=collection)
    )
    run, _created = repository.create_or_get_matter_source_run(
        business_id="business-1",
        matter_id="matter-1",
        tool_slug="legal_matter_obligation_extraction",
        workflow_kind="legal_matter_obligation_review",
        source_scope_key="source-scope-1",
        source_packet_hash="packet-hash-1",
        source_manifest={"sources": [{"source_ref": "matter:matter-1"}]},
        covered_manifest={"sources": [{"source_ref": "matter:matter-1"}]},
        source_coverage={"covered_source_count": 1},
        document_ids=[],
        idempotency_key="obligation-review-key-3",
        token_budget=8000,
    )
    repository.mark_started(business_id="business-1", run_id=run["run_id"])
    repository.mark_obligation_review_completed(
        business_id="business-1",
        run_id=run["run_id"],
        status="completed",
        actual_tokens=123,
        candidates_produced=1,
        candidates_created=1,
        candidates_updated=0,
        candidates_linked_to_existing=0,
        candidates_downgraded=0,
        candidates_rejected=0,
    )

    superseded = repository.mark_superseded(business_id="business-1", run_id=run["run_id"])
    late_failure = repository.mark_failed(
        business_id="business-1",
        run_id=run["run_id"],
        degraded_reason="late poison message",
    )

    assert superseded["status"] == "superseded"
    assert late_failure["status"] == "superseded"
    assert collection.rows[0]["status"] == "superseded"
    assert collection.rows[0]["actual_tokens"] == 123


def test_action_ledger_ai_review_upsert_does_not_overwrite_lawyer_reviewed_rows():
    now = datetime.now(timezone.utc)
    collection = FakeMongoCollection(
        rows=[
            _action_doc(
                action_id="action-reviewed",
                now=now,
                description="File reply by 10 June as confirmed by lawyer.",
                review_status="verified",
                obligation_group_key="reply-filing",
                source_signature_key="source-v1",
                source_refs=[{"type": "court_snapshot", "source_id": "snap-1"}],
            )
        ]
    )
    repository = LegalActionLedgerRepository(
        FakeMongo(collection_name=LegalActionLedgerRepository.COLLECTION_NAME, collection=collection)
    )

    result = repository.upsert_ai_review_candidates(
        business_id="business-1",
        matter_id="matter-1",
        extraction_run_id="run-2",
        actions=[
            _candidate_action(
                description="AI wants to rewrite this direction.",
                obligation_group_key="reply-filing",
                source_signature_key="source-v1",
                source_refs=[
                    {"type": "court_snapshot", "source_id": "snap-1"},
                    {"type": "lawyer_note", "source_id": "note-1"},
                ],
            )
        ],
    )

    stored = collection.rows[0]
    assert result["linked_to_existing_count"] == 1
    assert result["updated_count"] == 0
    assert result["created_count"] == 0
    assert stored["review_status"] == "verified"
    assert stored["description"] == "File reply by 10 June as confirmed by lawyer."
    assert stored["last_seen_run_id"] == "run-2"
    assert stored["source_refs"] == [
        {"type": "court_snapshot", "source_id": "snap-1"},
        {"type": "lawyer_note", "source_id": "note-1"},
    ]


def test_action_ledger_ai_review_upsert_updates_unreviewed_candidate_in_place():
    now = datetime.now(timezone.utc)
    collection = FakeMongoCollection(
        rows=[
            _action_doc(
                action_id="action-candidate",
                now=now,
                description="Old candidate wording",
                review_status="unreviewed",
                obligation_group_key="reply-filing",
                source_signature_key="source-v1",
            )
        ]
    )
    repository = LegalActionLedgerRepository(
        FakeMongo(collection_name=LegalActionLedgerRepository.COLLECTION_NAME, collection=collection)
    )

    result = repository.upsert_ai_review_candidates(
        business_id="business-1",
        matter_id="matter-1",
        extraction_run_id="run-2",
        actions=[
            _candidate_action(
                description="Updated candidate wording",
                obligation_group_key="reply-filing",
                source_signature_key="source-v1",
            )
        ],
    )

    stored = collection.rows[0]
    assert result["updated_count"] == 1
    assert result["created_count"] == 0
    assert stored["description"] == "Updated candidate wording"
    assert stored["review_status"] == "unreviewed"
    assert stored["last_seen_run_id"] == "run-2"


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


def _action_doc(
    *,
    action_id: str,
    now: datetime,
    description: str,
    review_status: str,
    obligation_group_key: str,
    source_signature_key: str,
    source_refs: list[dict] | None = None,
) -> dict:
    return {
        "_id": action_id,
        "action_id": action_id,
        "business_id": "business-1",
        "matter_id": "matter-1",
        "action_type": "legal_obligation",
        "description": description,
        "priority": "normal",
        "status": "open",
        "review_status": review_status,
        "lifecycle_status": "open",
        "proof_status": "no_proof",
        "relevance": "our_side",
        "confidence_label": "candidate",
        "trust_state": "user_verified" if review_status == "verified" else "ai_extracted_needs_review",
        "is_active": True,
        "obligation_group_key": obligation_group_key,
        "source_signature_key": source_signature_key,
        "source_refs": source_refs or [{"type": "court_snapshot", "source_id": "snap-1"}],
        "source_document_ids": [],
        "provenance": {
            "source_type": "ai_extracted",
            "source_refs": _source_ref_keys(source_refs or [{"type": "court_snapshot", "source_id": "snap-1"}]),
            "source_document_ids": [],
            "confidence": "high",
            "tool_slug": "legal_matter_obligation_extraction",
            "metadata": {},
        },
        "created_at": now,
        "updated_at": now,
    }


def _candidate_action(
    *,
    description: str,
    obligation_group_key: str,
    source_signature_key: str,
    source_refs: list[dict] | None = None,
) -> dict:
    refs = source_refs or [{"type": "court_snapshot", "source_id": "snap-1"}]
    return {
        "action_type": "legal_obligation",
        "description": description,
        "priority": "normal",
        "status": "open",
        "review_status": "unreviewed",
        "lifecycle_status": "open",
        "proof_status": "no_proof",
        "relevance": "our_side",
        "confidence": 0.82,
        "confidence_label": "candidate",
        "trust_state": "ai_extracted_needs_review",
        "is_obligation": True,
        "reasoning_summary": "Source-linked candidate.",
        "obligation_group_key": obligation_group_key,
        "source_signature_key": source_signature_key,
        "source_refs": refs,
        "source_document_ids": [],
        "provenance": {
            "source_type": "ai_extracted",
            "source_refs": _source_ref_keys(refs),
            "source_document_ids": [],
            "confidence": "high",
            "tool_slug": "legal_matter_obligation_extraction",
            "metadata": {},
        },
    }


def _source_ref_keys(refs: list[dict]) -> list[str]:
    keys: list[str] = []
    for ref in refs:
        key = ":".join(str(part) for part in [ref.get("type"), ref.get("source_id"), ref.get("locator")] if part)
        if key and key not in keys:
            keys.append(key)
    return keys
