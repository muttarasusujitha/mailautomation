from datetime import datetime

import pytest

from app.toc_generation_agent import _business_dates, _training_start_date


@pytest.mark.parametrize("text", [
    "21-25 September 2026",
    "21 \u2013 25 September 2026",
    "21 to 25 September 2026",
    "21 Sep - 25 Sep 2026",
    "21 September to 25 September 2026",
    "September 21-25, 2026",
    "Sep 21 - Sep 25, 2026",
    "Training dates: 21-25 September 2026 (Mon-Fri)",
])
def test_date_ranges_start_on_the_first_day(text):
    assert _training_start_date(text) == datetime(2026, 9, 21)


@pytest.mark.parametrize("text,expected", [
    ("25 September 2026", datetime(2026, 9, 25)),
    ("2027-01-15 to 2027-01-16", datetime(2027, 1, 15)),
    ("November 1, 2026 to November 15, 2026", datetime(2026, 11, 1)),
    ("10 September 2026 to 7 October 2026", datetime(2026, 9, 10)),
    ("28 Sep - 2 Oct 2026", datetime(2026, 9, 28)),
    ("", None),
])
def test_single_dates_and_full_ranges_are_unchanged(text, expected):
    assert _training_start_date(text) == expected


def test_range_schedule_runs_monday_to_saturday_from_the_start_date():
    assert _business_dates(_training_start_date("21-25 September 2026"), 7) == [
        "21-Sep-2026", "22-Sep-2026", "23-Sep-2026", "24-Sep-2026", "25-Sep-2026", "26-Sep-2026", "28-Sep-2026",
    ]
