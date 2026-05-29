from services.verticals.legal.matters.source_context.court_signal_summary import (
    court_signal_count,
    highest_signal_severity,
    summary_relevant_court_signals,
)


def test_summary_relevant_court_signals_keeps_high_value_signals_only() -> None:
    signals = [
        {"change_kind": "label_cleanup", "severity": "low", "materiality_score": 10},
        {"change_kind": "new_hearing", "severity": "medium", "materiality_score": 50},
        {"change_kind": "new_order", "severity": "high", "materiality_score": 60},
        {"change_kind": "next_date_changed", "severity": "critical", "materiality_score": 80},
    ]

    compact = summary_relevant_court_signals(signals, max_medium=1)

    assert [item["change_kind"] for item in compact] == [
        "next_date_changed",
        "new_order",
        "new_hearing",
    ]


def test_court_signal_count_and_highest_severity_read_source_delta_signals() -> None:
    source_delta = {
        "court_snapshot_changes": [
            {
                "change_signals": [
                    {"change_kind": "new_hearing", "severity": "medium"},
                    {"change_kind": "decision_date_added", "severity": "critical"},
                ]
            }
        ]
    }

    assert court_signal_count(source_delta) == 2
    assert highest_signal_severity(source_delta) == "critical"
