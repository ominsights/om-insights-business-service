from datetime import datetime, timezone

from services.verticals.legal.providers.ecourts_india.source_view import (
    SOURCE_VIEW_VERSION,
    EcourtsIndiaSourceViewBuilder,
)
from services.verticals.legal.sync.refresh_summary import build_refresh_summary
from services.verticals.legal.sync.source_diff import (
    change_signal_drafts_from_source_deltas,
    diff_source_views,
    source_diff_summary,
)


def _raw_case(**overrides):
    court_case_data = {
        "cnr": "ABCD123456789012",
        "caseStatus": "PENDING",
        "petitioners": ["Alpha"],
        "respondents": ["Beta"],
        "caseType": "CS",
        "cnrCourtCode": "DLCB01",
        "filingNumber": "F-1",
        "registrationNumber": "R-1",
        "registrationDate": "2026-01-01",
        "nextHearingDate": "2026-06-15",
        "historyOfCaseHearings": [
            {
                "businessOnDate": "2026-05-20",
                "purposeOfListing": "Arguments",
                "judge": "Judge A",
            }
        ],
        "interimOrders": [
            {
                "orderDate": "2026-05-20",
                "description": "Order",
                "orderUrl": "https://files.example/court/orders/ORD-1.pdf?token=abc",
            }
        ],
    }
    court_case_data.update(overrides)
    return {
        "data": {"courtCaseData": court_case_data},
        "descriptions": {
            "enumLookup": {
                "caseStatus": {"PENDING": "Pending"},
                "caseType": {"CS": "Civil Suit"},
                "courtCode": {"DLCB01": "District Court"},
            }
        },
        "files": {
            "files": [
                {
                    "pdfFile": "https://files.example/court/orders/ORD-1.pdf?signature=one",
                    "markdownFile": "https://files.example/court/orders/ORD-1.md?signature=one",
                }
            ]
        },
        "entityInfo": {"dateModified": "2026-05-28T00:00:00Z"},
    }


def test_source_view_hash_ignores_key_order_transport_noise_and_url_query_churn():
    builder = EcourtsIndiaSourceViewBuilder()
    raw = _raw_case()
    reordered = {
        "entityInfo": {"dateModified": "2026-05-29T00:00:00Z"},
        "files": {
            "files": [
                {
                    "markdownFile": "https://files.example/court/orders/ORD-1.md?signature=two",
                    "pdfFile": "https://files.example/court/orders/ORD-1.pdf?signature=two",
                }
            ]
        },
        "descriptions": raw["descriptions"],
        "data": {"courtCaseData": dict(reversed(list(raw["data"]["courtCaseData"].items())))},
    }

    assert builder.build(raw)["source_view_hash"] == builder.build(reordered)["source_view_hash"]


def test_source_view_hash_ignores_nested_null_and_blank_provider_values():
    builder = EcourtsIndiaSourceViewBuilder()
    clean = _raw_case()
    noisy = _raw_case(
        emptyScalar="   ",
        interimOrders=[
            {
                "orderDate": "2026-05-20",
                "description": "Order",
                "orderUrl": "https://files.example/court/orders/ORD-1.pdf?token=abc",
                "blankOrderUrl": " ",
                "nullOrderUrl": None,
            }
        ],
        newCourtSpecificBlock=[
            {
                "blank": "   ",
                "nested": {"empty": "", "none": None, "items": ["", None, "   "]},
            }
        ],
    )
    noisy["files"]["files"][0]["emptyPdfFile"] = "   "
    noisy["files"]["files"][0]["nullMarkdownFile"] = None

    assert builder.raw_payload_hash(clean)
    assert builder.raw_payload_hash(noisy)
    assert builder.raw_payload_hash(clean) == builder.raw_payload_hash(noisy)
    assert builder.build(clean)["source_view_hash"] == builder.build(noisy)["source_view_hash"]


def test_source_view_hash_ignores_array_order_when_identity_and_content_are_stable():
    builder = EcourtsIndiaSourceViewBuilder()
    raw = _raw_case(
        interimOrders=[
            {
                "orderDate": "2026-05-20",
                "description": "Order A",
                "orderUrl": "https://files.example/court/orders/ORD-A.pdf?token=one",
            },
            {
                "orderDate": "2026-05-21",
                "description": "Order B",
                "orderUrl": "https://files.example/court/orders/ORD-B.pdf?token=one",
            },
        ]
    )
    reordered = _raw_case(
        interimOrders=[
            {
                "description": "Order B",
                "orderUrl": "https://files.example/court/orders/ORD-B.pdf?token=two",
                "orderDate": "2026-05-21",
            },
            {
                "description": "Order A",
                "orderUrl": "https://files.example/court/orders/ORD-A.pdf?token=two",
                "orderDate": "2026-05-20",
            },
        ]
    )

    assert builder.build(raw)["source_view_hash"] == builder.build(reordered)["source_view_hash"]


def test_source_view_preserves_duplicate_identity_records_with_different_content():
    builder = EcourtsIndiaSourceViewBuilder()
    raw = _raw_case(
        interlocutoryApplications=[
            {"regNo": "IA-1-2026", "status": "Pending", "remark": "Filed"},
            {"regNo": "IA-1-2026", "status": "Disposed", "remark": "Allowed"},
        ]
    )
    reversed_raw = _raw_case(
        interlocutoryApplications=[
            {"regNo": "IA-1-2026", "status": "Disposed", "remark": "Allowed"},
            {"regNo": "IA-1-2026", "status": "Pending", "remark": "Filed"},
        ]
    )
    view = builder.build(raw)
    reversed_view = builder.build(reversed_raw)

    assert view["source_view_hash"] == reversed_view["source_view_hash"]

    application_keys = set(view["families"]["applications"])

    assert "application:ia-1-2026" not in application_keys
    assert len([key for key in application_keys if key.startswith("application:ia-1-2026")]) == 2


def test_source_view_keeps_single_identity_record_unsuffixed_when_no_collision():
    view = EcourtsIndiaSourceViewBuilder().build(
        _raw_case(
            interlocutoryApplications=[
                {"regNo": "IA-1-2026", "status": "Pending", "remark": "Filed"},
            ]
        )
    )

    application_keys = set(view["families"]["applications"])

    assert "application:ia-1-2026" in application_keys


def test_source_view_tracks_unmapped_complex_blocks_as_qa_candidates_only():
    builder = EcourtsIndiaSourceViewBuilder()
    previous = builder.build(_raw_case())
    fresh = builder.build(
        _raw_case(
            newCourtSpecificBlock=[
                {"slot": "A", "remark": "Court-specific value"},
            ]
        )
    )

    deltas = diff_source_views(previous, fresh)
    unmapped = [delta for delta in deltas if delta.family == "unmapped_provider_blocks"]

    assert unmapped
    assert all(delta.materiality == "qa_pattern_candidate" for delta in unmapped)
    assert change_signal_drafts_from_source_deltas(
        unmapped,
        detected_at=datetime(2026, 5, 28, tzinfo=timezone.utc),
        snapshot_id="fresh",
    ) == []


def test_source_view_identity_keys_match_fixed_family_rules():
    view = EcourtsIndiaSourceViewBuilder().build(_raw_case())

    assert view["view_version"] == SOURCE_VIEW_VERSION
    assert "fact:next_date" in view["families"]["court_facts"]
    assert "order:ord-1.pdf" in view["families"]["orders"]
    assert "order_file:ord-1.pdf" in view["families"]["order_files"]
    assert any(key.startswith("hearing:2026-05-20:arguments:judge-a") for key in view["families"]["hearing_history"])


def test_source_diff_creates_review_signals_from_raw_source_changes():
    builder = EcourtsIndiaSourceViewBuilder()
    previous = builder.build(_raw_case())
    fresh = builder.build(
        _raw_case(
            nextHearingDate="2026-07-10",
            historyOfCaseHearings=[
                {
                    "businessOnDate": "2026-05-20",
                    "purposeOfListing": "Arguments",
                    "judge": "Judge A",
                },
                {
                    "businessOnDate": "2026-06-15",
                    "purposeOfListing": "Orders",
                    "judge": "Judge B",
                },
            ],
            interlocutoryApplications=[
                {"regNo": "IA-1-2026", "filingDate": "2026-06-01", "status": "Pending"}
            ],
        )
    )

    deltas = diff_source_views(previous, fresh)
    summary = source_diff_summary(deltas, diff_base_snapshot_id="base", fresh_snapshot_id="fresh")
    drafts = change_signal_drafts_from_source_deltas(
        deltas,
        detected_at=datetime(2026, 5, 28, tzinfo=timezone.utc),
        snapshot_id="fresh",
    )
    kinds = {draft.change_kind for draft in drafts}

    assert summary["source_diff_count"] >= 3
    assert "next_date_changed" in kinds
    assert "new_timeline_events" in kinds
    assert "new_application_records" in kinds


def test_source_diff_treats_provider_record_removal_as_quiet_by_default():
    builder = EcourtsIndiaSourceViewBuilder()
    previous = builder.build(_raw_case(interimOrders=[{"orderDate": "2026-05-20", "description": "Order"}]))
    fresh = builder.build(_raw_case(interimOrders=[]))

    deltas = diff_source_views(previous, fresh)

    assert any(delta.family == "orders" and delta.change_type == "removed" for delta in deltas)
    assert all(delta.materiality != "review_signal" for delta in deltas if delta.change_type == "removed")


def test_unknown_source_family_becomes_qa_candidate_not_lawyer_signal():
    previous = {"families": {}}
    fresh = {
        "families": {
            "new_family": {
                "new_family:abc": {
                    "family": "new_family",
                    "identity_key": "new_family:abc",
                    "source_ref": "data.new[0]",
                    "source_refs": ["data.new[0]"],
                    "values": {"raw": "value"},
                    "summary": {"raw": "value"},
                    "content_hash": "hash-1",
                }
            }
        }
    }

    deltas = diff_source_views(previous, fresh)

    assert deltas[0].materiality == "qa_pattern_candidate"
    assert change_signal_drafts_from_source_deltas(
        deltas,
        detected_at=datetime(2026, 5, 28, tzinfo=timezone.utc),
        snapshot_id="fresh",
    ) == []


def test_refresh_summary_is_deterministic_and_one_line():
    builder = EcourtsIndiaSourceViewBuilder()
    previous = builder.build(_raw_case())
    fresh = builder.build(_raw_case(nextHearingDate="2026-06-30"))
    deltas = diff_source_views(previous, fresh)

    summary = build_refresh_summary(
        deltas=deltas,
        last_checked=datetime(2026, 5, 20, tzinfo=timezone.utc),
        fresh_as_of=datetime(2026, 5, 28, tzinfo=timezone.utc),
        diff_base_snapshot_id="base",
        fresh_snapshot_id="fresh",
    )

    assert summary.headline == "next date moved to 30 Jun."
    assert summary.review_signal_count == 1


def test_refresh_summary_handles_baseline_reset_without_false_signals():
    summary = build_refresh_summary(
        deltas=[],
        last_checked=None,
        fresh_as_of=datetime(2026, 5, 28, tzinfo=timezone.utc),
        diff_base_snapshot_id="base",
        fresh_snapshot_id="fresh",
        baseline_reset=True,
    )

    assert summary.headline == "Fresh court record checked. Baseline was reset."
    assert summary.review_signal_count == 0
