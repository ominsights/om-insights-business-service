from datetime import date

import pytest

from services.verticals.legal.matter_service import LegalMatterService


@pytest.mark.parametrize(
    "date_filter,expected",
    [
        ("today", ("2026-05-14", "2026-05-14")),
        ("week", ("2026-05-14", "2026-05-21")),
        ("this_month", ("2026-05-14", "2026-05-31")),
        ("next_month", ("2026-06-01", "2026-06-30")),
        (None, (None, None)),
    ],
)
def test_matter_list_date_filter_ranges(date_filter, expected):
    service = LegalMatterService.__new__(LegalMatterService)

    assert (
        service._matter_list_next_date_range(date_filter, today=date(2026, 5, 14))
        == expected
    )


def test_next_month_filter_handles_year_rollover():
    service = LegalMatterService.__new__(LegalMatterService)

    assert service._matter_list_next_date_range(
        "next_month", today=date(2026, 12, 28)
    ) == (
        "2027-01-01",
        "2027-01-31",
    )


def test_next_month_filter_handles_february_month_end():
    service = LegalMatterService.__new__(LegalMatterService)

    assert service._matter_list_next_date_range(
        "next_month", today=date(2026, 1, 31)
    ) == (
        "2026-02-01",
        "2026-02-28",
    )
