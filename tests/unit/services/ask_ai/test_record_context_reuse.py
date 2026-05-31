from services.ask_ai.session_scope import build_ce_scope_payload, default_session_scope
from tests.unit.support.fakes.ask_ai import scope_dependencies as _container


def test_record_scope_followup_reuses_stored_context_hash_without_rebuilding_full_packet():
    calls = {"count": 0}

    def builder(**kwargs):
        calls["count"] += 1
        if calls["count"] > 1:
            raise AssertionError("record context should not rebuild for an ordinary follow-up")
        return {
            "document_ids": ["doc-a"],
            "source_blocks": [
                {
                    "source_type": "record_details",
                    "label": "Matter details",
                    "content": "Matter details from Business Service.",
                    "count": 1,
                }
            ],
            "source_coverage": {"linked_document_count": 1},
            "record": {"label": "Matter 1"},
        }

    first = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope={
            **default_session_scope(revision=4),
            "mode": "record",
            "record": {"domain": "legal", "kind": "matter", "id": "matter-1"},
        },
        query="Summarize this matter",
        request_id="req-1",
        session_id="session_opaque",
        scope_context_builder=builder,
    )
    followup = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope=first.active_context,
        query="Explain that in simpler terms",
        request_id="req-2",
        session_id="session_opaque",
        scope_context_builder=builder,
    )

    assert calls["count"] == 1
    assert followup.record_context is None
    assert followup.filters == {"document_ids": ["doc-a"]}
    assert followup.metadata["record_context_hash"] == first.active_context["record"]["record_context_hash"]
    assert followup.metadata["record_context_source"] == "stored_session_scope"
    assert followup.record_scope_metadata["hydrated_from_record_context_memory"] is True


def test_record_scope_freshness_query_rebuilds_even_when_hash_is_stored():
    calls = {"count": 0}

    def builder(**kwargs):
        calls["count"] += 1
        return {
            "document_ids": ["doc-a"],
            "source_blocks": [
                {
                    "source_type": "record_details",
                    "label": "Matter details",
                    "content": f"Matter details build {calls['count']}.",
                    "count": 1,
                }
            ],
            "source_coverage": {"linked_document_count": 1},
            "record": {"label": "Matter 1"},
        }

    first = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope={
            **default_session_scope(revision=4),
            "mode": "record",
            "record": {"domain": "legal", "kind": "matter", "id": "matter-1"},
        },
        query="Summarize this matter",
        request_id="req-1",
        session_id="session_opaque",
        scope_context_builder=builder,
    )
    fresh = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope=first.active_context,
        query="What is the latest next date?",
        request_id="req-2",
        session_id="session_opaque",
        scope_context_builder=builder,
    )

    assert calls["count"] == 2
    assert fresh.record_context is not None
    assert fresh.metadata["record_context_source"] == "request_payload"


def test_record_scope_status_question_rebuilds_instead_of_reusing_stored_hash():
    calls = {"count": 0}

    def builder(**kwargs):
        calls["count"] += 1
        return {
            "source_blocks": [
                {
                    "source_type": "record_details",
                    "label": "Matter details",
                    "content": f"Matter status build {calls['count']}.",
                    "count": 1,
                }
            ],
            "record": {"label": "Matter 1"},
        }

    first = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope={
            **default_session_scope(),
            "mode": "record",
            "record": {"domain": "legal", "kind": "matter", "id": "matter-1"},
        },
        query="Summarize this matter",
        request_id="req-1",
        session_id="session_opaque",
        scope_context_builder=builder,
    )
    fresh = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope=first.active_context,
        query="What is the case status?",
        request_id="req-2",
        session_id="session_opaque",
        scope_context_builder=builder,
    )

    assert calls["count"] == 2
    assert fresh.record_context is not None
    assert fresh.metadata["record_context_source"] == "request_payload"


def test_record_scope_indian_date_language_rebuilds_instead_of_reusing_stored_hash():
    calls = {"count": 0}

    def builder(**kwargs):
        calls["count"] += 1
        return {
            "source_blocks": [
                {
                    "source_type": "record_details",
                    "label": "Matter details",
                    "content": f"Matter date build {calls['count']}.",
                    "count": 1,
                }
            ],
            "record": {"label": "Matter 1"},
        }

    first = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope={
            **default_session_scope(),
            "mode": "record",
            "record": {"domain": "legal", "kind": "matter", "id": "matter-1"},
        },
        query="Summarize this matter",
        request_id="req-1",
        session_id="session_opaque",
        scope_context_builder=builder,
    )
    fresh = build_ce_scope_payload(
        dependencies=_container(),
        business_id="biz",
        session_scope=first.active_context,
        query="kal ki tarikh kya hai?",
        request_id="req-2",
        session_id="session_opaque",
        scope_context_builder=builder,
    )

    assert calls["count"] == 2
    assert fresh.record_context is not None
    assert fresh.metadata["record_context_source"] == "request_payload"
