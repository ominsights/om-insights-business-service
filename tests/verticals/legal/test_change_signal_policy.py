from datetime import date, datetime, timezone

from models.verticals.legal import (
    LegalChangeSignalDraft,
    LegalProviderSource,
    LegalProviderTrustState,
)
from services.verticals.legal.policies.change_signal_evaluator import (
    evaluate_change_signal,
    sort_change_signals,
)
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

    reviewable = reviewable_change_signals_for_matter({"status": "active"}, [signal])

    assert len(reviewable) == 1
    assert reviewable[0]["change_kind"] == "status_changed"
    assert reviewable[0]["severity"] == "critical"


def test_next_date_signal_is_critical_and_urgent() -> None:
    signal = LegalChangeSignalDraft(
        provider=LegalProviderSource.ecourts_india,
        change_kind="next_date_changed",
        title="Next hearing date changed",
        detected_at=datetime(2026, 5, 17, tzinfo=timezone.utc),
        source_ref="refresh:snapshot-1:next_date",
        previous_value="2026-06-01",
        new_value="2026-05-18",
        trust_state=LegalProviderTrustState.provider_verified,
    )

    evaluated = evaluate_change_signal(signal, today=date(2026, 5, 17))

    assert evaluated.severity == "critical"
    assert evaluated.urgency == "tomorrow"
    assert evaluated.review_by == "2026-05-18"
    assert evaluated.materiality_score >= 90
    assert evaluated.resolution_key == 'next_date_changed:"2026-05-18"'


def test_business_text_risk_hints_raise_materiality_without_creating_obligation() -> None:
    signal = LegalChangeSignalDraft(
        provider=LegalProviderSource.ecourts_india,
        change_kind="last_business_changed",
        title="Court business updated",
        detected_at=datetime(2026, 5, 17, tzinfo=timezone.utc),
        source_ref="refresh:snapshot-1:last-business",
        previous_value="For reply",
        new_value="Respondent called absent. Last opportunity to file reply within two weeks.",
        trust_state=LegalProviderTrustState.provider_verified,
    )

    evaluated = evaluate_change_signal(
        signal,
        matter={"next_date": "2026-05-20"},
        today=date(2026, 5, 17),
    )

    assert evaluated.severity == "critical"
    assert evaluated.urgency == "this_week"
    assert "ex_parte_risk" in evaluated.reason_codes
    assert "compliance_deadline_risk" in evaluated.reason_codes
    assert evaluated.action_hint


def test_change_signal_sorting_prioritizes_materiality_over_recency() -> None:
    newer_medium = {
        "change_kind": "stage_changed",
        "title": "Stage changed",
        "new_value": "Arguments",
        "detected_at": datetime(2026, 5, 18, tzinfo=timezone.utc),
        "is_new_since_last_review": True,
    }
    older_critical = {
        "change_kind": "new_order_records",
        "title": "New order found",
        "new_value": {"new_count": 1, "records": [{"source_ref": "courtCaseData.orders[0]"}]},
        "detected_at": datetime(2026, 5, 17, tzinfo=timezone.utc),
        "is_new_since_last_review": True,
    }

    ordered = sort_change_signals([newer_medium, older_critical], today=date(2026, 5, 17))

    assert [signal["change_kind"] for signal in ordered] == ["new_order_records", "stage_changed"]


def test_connected_matter_signal_does_not_treat_filing_number_as_review_date() -> None:
    signal = LegalChangeSignalDraft(
        provider=LegalProviderSource.ecourts_india,
        change_kind="connected_matter_update",
        title="Connected matter record found",
        detected_at=datetime(2026, 5, 27, tzinfo=timezone.utc),
        source_ref="tribunalCaseData.ncltParentCase",
        new_value={
            "records": [
                {
                    "relationship": "parent",
                    "case_number": "C.P. (IB)/25/PB/2018",
                    "record": {
                        "filingNo": "0710102416272018",
                        "caseNo": "C.P. (IB)/25/PB/2018",
                        "filingDate": "2018-05-02",
                        "status": "Pending",
                    },
                }
            ]
        },
        trust_state=LegalProviderTrustState.provider_verified,
    )

    evaluated = evaluate_change_signal(signal, today=date(2026, 5, 27))

    assert evaluated.review_by is None
    assert evaluated.urgency == "informational"
