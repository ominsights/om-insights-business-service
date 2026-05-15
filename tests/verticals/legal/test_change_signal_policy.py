from services.verticals.legal.policies.change_signal_policy import (
    is_non_material_change_signal,
    reviewable_change_signals_for_matter,
)


def test_non_material_status_alias_signal_is_hidden() -> None:
    assert is_non_material_change_signal(
        {
            "change_kind": "status_changed",
            "previous_value": "listed",
            "new_value": "active",
        }
    )


def test_provider_warnings_are_not_lawyer_reviewable_change_signals() -> None:
    assert is_non_material_change_signal({"change_kind": "provider_warnings"})


def test_resolved_active_status_signal_is_hidden_for_active_matter() -> None:
    reviewable = reviewable_change_signals_for_matter(
        {"status": "active"},
        [
            {
                "change_kind": "status_changed",
                "previous_value": "disposed",
                "new_value": "active",
                "is_new_since_last_review": True,
            }
        ],
    )

    assert reviewable == []


def test_material_status_signal_remains_reviewable() -> None:
    signal = {
        "change_kind": "status_changed",
        "previous_value": "active",
        "new_value": "disposed",
        "is_new_since_last_review": True,
    }

    assert reviewable_change_signals_for_matter({"status": "active"}, [signal]) == [
        signal
    ]
