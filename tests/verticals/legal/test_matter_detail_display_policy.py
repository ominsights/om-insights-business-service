from datetime import date, datetime, timedelta, timezone

from services.verticals.legal.policies.matter_detail_display import (
    build_matter_detail_primary_action,
    build_matter_detail_summary_line,
)


def test_primary_action_prioritizes_unreviewed_court_updates_before_directions():
    matter = {
        "matter_id": "matter-1",
        "unreviewed_change_signal_count": 1,
        "obligation_summary": {"candidates": 3},
    }

    action = build_matter_detail_primary_action(matter, today=date(2026, 6, 2))

    assert action["key"] == "review_court_updates"
    assert action["target_tab"] == "overview"


def test_primary_action_reviews_direction_candidates_on_obligations_tab():
    matter = {
        "matter_id": "matter-1",
        "unreviewed_change_signal_count": 0,
        "obligation_summary": {"candidates": 2},
    }

    action = build_matter_detail_primary_action(matter, today=date(2026, 6, 2))

    assert action == {
        "key": "review_directions",
        "label": "Review directions",
        "route": "/my/business/vertical/legal/matters/matter-1",
        "query_params": None,
        "target_tab": "obligations",
        "disabled": False,
        "reason": None,
    }


def test_primary_action_captures_outcome_for_today_listing_without_hearing_note():
    matter = {
        "matter_id": "matter-1",
        "next_date": "2026-06-02",
        "obligation_summary": {"candidates": 0},
    }

    action = build_matter_detail_primary_action(matter, timeline_events=[], today=date(2026, 6, 2))

    assert action["key"] == "capture_outcome"
    assert action["target_tab"] == "timeline"


def test_primary_action_skips_capture_when_today_hearing_note_exists():
    matter = {
        "matter_id": "matter-1",
        "next_date": "2026-06-02",
        "obligation_summary": {"candidates": 0},
    }
    timeline = [{"event_date": "2026-06-02", "hearing_note": "Adjourned"}]

    action = build_matter_detail_primary_action(matter, timeline_events=timeline, today=date(2026, 6, 2))

    assert action["key"] != "capture_outcome"


def test_primary_action_shows_disabled_sync_reason_when_cnr_is_missing():
    matter = {
        "matter_id": "matter-1",
        "next_date": "2026-06-04",
        "last_synced_at": datetime(2026, 5, 25, tzinfo=timezone.utc).isoformat(),
        "obligation_summary": {"candidates": 0},
    }

    action = build_matter_detail_primary_action(
        matter,
        latest_readiness_packet={"packet_id": "packet-1"},
        today=date(2026, 6, 2),
    )

    assert action["key"] == "sync_court_record"
    assert action["disabled"] is True
    assert action["reason"] == "CNR required to sync court record."


def test_primary_action_defaults_clean_terminal_matter_to_timeline():
    matter = {
        "matter_id": "matter-1",
        "status": "disposed",
        "case_lifecycle": {"state": "disposed"},
        "obligation_summary": {"candidates": 0},
    }

    action = build_matter_detail_primary_action(matter, today=date(2026, 6, 2))

    assert action["key"] == "view_timeline"
    assert action["target_tab"] == "timeline"


def test_summary_line_is_optional_for_new_matter_without_meaningful_state():
    assert build_matter_detail_summary_line({"status": "active"}) is None


def test_summary_line_combines_bs_owned_state_without_placeholder_copy():
    matter = {
        "status": "disposed",
        "case_lifecycle": {"state": "disposed"},
        "obligation_summary": {"candidates": 2, "confirmed": 1},
        "linked_document_links": [{"document_id": "doc-1", "role": "order"}],
        "last_synced_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
    }

    assert build_matter_detail_summary_line(matter) == (
        "Disposed matter, 2 directions to review, 1 confirmed direction, 1 order linked, checked yesterday"
    )
