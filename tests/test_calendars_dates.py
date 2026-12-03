from datetime import date

import pytest
from hypothesis import given, strategies as st

from bondengine.conventions import BusinessDayConvention as B, Calendar, add_months

D = date
WE = Calendar.weekends_only()
IN = Calendar.india()


def test_add_months_clamps_and_does_not_drift():
    assert add_months(D(2023, 8, 31), 6) == D(2024, 2, 29)
    assert add_months(D(2023, 8, 31), 6, eom=True) == D(2024, 2, 29)
    # anchor-based: going back 12 months from 31 Aug 2025 hits Aug 31, never 28
    assert add_months(D(2025, 8, 31), -12) == D(2024, 8, 31)
    assert add_months(D(2025, 2, 28), -6, eom=True) == D(2024, 8, 31)
    assert add_months(D(2025, 2, 28), -6) == D(2024, 8, 28)
    assert add_months(D(2024, 1, 31), 1) == D(2024, 2, 29)


def test_modified_following_does_not_cross_month():
    sat = D(2023, 9, 30)  # Saturday
    assert WE.adjust(sat, B.FOLLOWING) == D(2023, 10, 2)
    assert WE.adjust(sat, B.MODIFIED_FOLLOWING) == D(2023, 9, 29)
    assert WE.adjust(sat, B.PRECEDING) == D(2023, 9, 29)
    assert WE.adjust(sat, B.UNADJUSTED) == sat


def test_india_fixed_holidays_roll():
    assert D(2025, 8, 15).weekday() == 4  # Friday, Independence Day
    assert IN.adjust(D(2025, 8, 15), B.FOLLOWING) == D(2025, 8, 18)
    # Following from Sat 30 Sep 2023 lands on Mon 2 Oct = Gandhi Jayanti -> Tue 3 Oct
    assert IN.adjust(D(2023, 9, 30), B.FOLLOWING) == D(2023, 10, 3)


def test_extra_one_off_holidays():
    cal = Calendar.india(extra_holidays=frozenset({D(2025, 3, 14)}))  # a Friday
    assert not cal.is_business_day(D(2025, 3, 14))
    assert cal.adjust(D(2025, 3, 14), B.FOLLOWING) == D(2025, 3, 17)


@given(st.dates(min_value=D(2000, 1, 1), max_value=D(2090, 1, 1)), st.sampled_from(list(B)))
def test_adjust_returns_business_day_and_is_idempotent(d, conv):
    a = IN.adjust(d, conv)
    if conv is not B.UNADJUSTED:
        assert IN.is_business_day(a)
    assert IN.adjust(a, conv) == a
    if conv is B.FOLLOWING:
        assert a >= d
    if conv is B.PRECEDING:
        assert a <= d
    if conv is B.MODIFIED_FOLLOWING:
        assert a.month == d.month
