from datetime import date, timedelta
from fractions import Fraction

import pytest
from hypothesis import given, strategies as st

from bondengine.conventions import DayCount, day_count, year_fraction

D = date


def test_act_act_isda_spans_leap_boundary():
    # ISDA 2006 example: 1 Nov 2003 -> 1 May 2004 = 61/365 + 121/366
    yf = year_fraction(D(2003, 11, 1), D(2004, 5, 1), DayCount.ACT_ACT_ISDA)
    assert yf == Fraction(61, 365) + Fraction(121, 366)
    assert float(yf) == pytest.approx(0.497724, abs=1e-6)


def test_act_act_isda_same_leap_year():
    assert year_fraction(D(2024, 1, 1), D(2024, 7, 1), DayCount.ACT_ACT_ISDA) == Fraction(182, 366)


def test_act_act_isda_full_years_are_integers():
    assert year_fraction(D(2020, 3, 15), D(2023, 3, 15), DayCount.ACT_ACT_ISDA) == (
        Fraction(292, 366) + 2 + Fraction(73, 365)
    )
    # exact whole-year anniversaries from Jan 1 are integers
    assert year_fraction(D(2020, 1, 1), D(2023, 1, 1), DayCount.ACT_ACT_ISDA) == 3


def test_act_act_icma_regular_semiannual_period_is_exactly_half():
    yf = year_fraction(
        D(2003, 11, 1), D(2004, 5, 1), DayCount.ACT_ACT_ICMA,
        ref_start=D(2003, 11, 1), ref_end=D(2004, 5, 1), frequency=2,
    )
    assert yf == Fraction(1, 2)


def test_act_act_icma_requires_reference_period():
    with pytest.raises(ValueError):
        year_fraction(D(2024, 1, 1), D(2024, 2, 1), DayCount.ACT_ACT_ICMA)


def test_act360_act365f():
    assert year_fraction(D(2024, 1, 1), D(2024, 7, 1), DayCount.ACT_360) == Fraction(182, 360)
    assert year_fraction(D(2024, 1, 1), D(2024, 7, 1), DayCount.ACT_365F) == Fraction(182, 365)


@pytest.mark.parametrize(
    "d1,d2,conv,expected",
    [
        # Month-end cases (Excel DAYS360 basis 0 == 30/360 US)
        (D(2023, 1, 31), D(2023, 3, 1), DayCount.THIRTY_360_US, 31),
        (D(2023, 2, 28), D(2023, 3, 31), DayCount.THIRTY_360_US, 30),   # Feb EOM -> 30
        (D(2023, 2, 28), D(2024, 2, 28), DayCount.THIRTY_360_US, 358),  # 2024-02-28 not EOM
        (D(2024, 2, 29), D(2024, 3, 31), DayCount.THIRTY_360_US, 30),
        (D(2023, 2, 28), D(2024, 2, 29), DayCount.THIRTY_360_US, 360),  # both Feb EOM
        (D(2023, 1, 29), D(2023, 3, 31), DayCount.THIRTY_360_US, 62),
        # 30E differs: day 31 always -> 30
        (D(2023, 1, 29), D(2023, 3, 31), DayCount.THIRTY_E_360, 61),
        (D(2023, 1, 30), D(2023, 3, 31), DayCount.THIRTY_E_360, 60),
        # Bond basis
        (D(2023, 1, 31), D(2023, 3, 31), DayCount.THIRTY_360_BOND, 60),
        (D(2023, 1, 29), D(2023, 3, 31), DayCount.THIRTY_360_BOND, 62),
        # Full year
        (D(2023, 5, 15), D(2024, 5, 15), DayCount.THIRTY_360_US, 360),
    ],
)
def test_thirty_360_known_values(d1, d2, conv, expected):
    assert day_count(d1, d2, conv) == expected


def test_reversed_dates_rejected():
    with pytest.raises(ValueError):
        year_fraction(D(2024, 2, 1), D(2024, 1, 1), DayCount.ACT_360)


dates = st.dates(min_value=D(1990, 1, 1), max_value=D(2080, 12, 31))


@given(dates, st.integers(0, 20000), st.sampled_from(list(DayCount)[:-1]))
def test_additivity_and_nonnegativity(a, span, conv):
    """year_fraction >= 0, zero iff same date, and ACT-based fractions are additive."""
    b = a + timedelta(days=span)
    yf = year_fraction(a, b, conv)
    assert yf >= 0
    if a == b:
        assert yf == 0
    elif not conv.value.startswith("30"):
        assert yf > 0  # 30/360 may legitimately give 0 across e.g. 30th->31st
    if conv in (DayCount.ACT_360, DayCount.ACT_365F):
        mid = a + timedelta(days=span // 2)
        assert year_fraction(a, mid, conv) + year_fraction(mid, b, conv) == yf


@given(dates, st.integers(1, 20000))
def test_act_act_isda_additive(a, span):
    b = a + timedelta(days=span)
    mid = a + timedelta(days=span // 2)
    assert year_fraction(a, mid, DayCount.ACT_ACT_ISDA) + year_fraction(
        mid, b, DayCount.ACT_ACT_ISDA
    ) == year_fraction(a, b, DayCount.ACT_ACT_ISDA)
