from services.verticals.legal.matters.source_context.court_signal_summary import (
    court_refresh_mode_from_delta,
)


def test_court_snapshot_next_date_delta_requires_court_refresh() -> None:
    assert (
        court_refresh_mode_from_delta(
            {
                "court_snapshot_changes": [
                    {
                        "change_signals": [
                            {
                                "change_kind": "next_date_changed",
                                "severity": "critical",
                                "new_value": "2026-05-07",
                            }
                        ]
                    }
                ]
            }
        )
        == "court_refresh_required"
    )


def test_court_snapshot_application_delta_requires_court_refresh() -> None:
    assert (
        court_refresh_mode_from_delta(
            {
                "court_snapshot_changes": [
                    {
                        "change_signals": [
                            {
                                "change_kind": "new_application_records",
                                "severity": "critical",
                                "new_value": {"new_count": 4},
                                "suggested_research_query": "latest NCLT IA practice",
                            }
                        ]
                    }
                ]
            }
        )
        == "court_refresh_required"
    )


def test_pure_research_signal_remains_research_suggested() -> None:
    assert (
        court_refresh_mode_from_delta(
            {
                "court_snapshot_changes": [
                    {
                        "change_signals": [
                            {
                                "change_kind": "new_legal_issue",
                                "severity": "medium",
                                "suggested_research_query": "CPC amendment latest case law",
                            }
                        ]
                    }
                ]
            }
        )
        == "research_refresh_suggested"
    )
