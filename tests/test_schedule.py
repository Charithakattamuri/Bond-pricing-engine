from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest
from hypothesis import given, settings, strategies as st

from bondengine.conventions import BusinessDayConvention as B, Calendar, DayCount, add_months
from bondengine.instruments import Bond, StubRule
from bondengine.numeric import frac_to_decimal
from bondengine.schedule import build_schedule

D = date
WE = Calendar.weekends_only()


def mk(issue, mat, rate="0.08", freq=2, **kw):
    kw.setdefault("calendar", WE)
    return Bond(issue, mat, rate, freq, **kw)


def bounds(s):
    return [s.periods[0].accrual_start] + [p.accrual_end for p in s.periods]


# ---- Bond validation -------------------------------------------------------
def test_bond_validation():
    with pytest.raises(ValueError):
        mk(D(2025, 1, 1), D(2024, 1, 1))
    with pytest.raises(ValueError):
        mk(D(2024, 1, 1), D(2025, 1, 1), freq=3)
    with pytest.raises(ValueError):
        mk(D(2024, 1, 1), D(2025, 1, 1), rate="-0.01")
    with pytest.raises(ValueError):
        Bond(D(2024, 1, 1), D(2025, 1, 1), "0.05", 0)  # zero-coupon must have rate 0


def test_float_input_has_no_binary_noise():
    assert mk(D(2024, 1, 1), D(2025, 1, 1), 0.07).coupon_rate == Decimal("0.07")


# ---- Regular schedule ------------------------------------------------------
def test_regular_semiannual_10y():
    b = mk(D(2024, 6, 15), D(2034, 6, 15))
    s = build_schedule(b)
    assert len(s.periods) == 20 and not any(p.is_stub for p in s.periods)
    for p in s.periods:  # 30/360 on mid-month dates -> exactly rate/freq * face
        assert s.coupon_amount(p) == Decimal("4.0")
    flows = s.cashflows()
    assert flows[-1].kind == "principal" and flows[-1].amount == Decimal(100)
    assert len(flows) == 21


def test_contiguous_and_ends_at_maturity():
    b = mk(D(2024, 3, 10), D(2026, 6, 15))
    bs = bounds(build_schedule(b))
    assert bs[0] == b.issue_date and bs[-1] == b.maturity_date
    assert bs == sorted(set(bs))


# ---- Stubs -----------------------------------------------------------------
def test_short_first_stub():
    b = mk(D(2024, 3, 10), D(2026, 6, 15))
    s = build_schedule(b)
    assert bounds(s) == [D(2024, 3, 10), D(2024, 6, 15), D(2024, 12, 15), D(2025, 6, 15),
                         D(2025, 12, 15), D(2026, 6, 15)]
    assert [p.is_stub for p in s.periods] == [True, False, False, False, False]
    # 30/360: 3/10 -> 6/15 = 95 days
    expected = frac_to_decimal(Fraction(100) * Fraction("0.08") * Fraction(95, 360))  # exact rational
    assert abs(s.coupon_amount(s.periods[0]) - expected) < Decimal("1e-45")


def test_long_first_stub_merges():
    b = mk(D(2024, 3, 10), D(2026, 6, 15), stub=StubRule.LONG)
    s = build_schedule(b)
    assert bounds(s) == [D(2024, 3, 10), D(2024, 12, 15), D(2025, 6, 15), D(2025, 12, 15),
                         D(2026, 6, 15)]


def test_icma_short_and_long_stub_fractions():
    short = build_schedule(mk(D(2024, 3, 10), D(2026, 6, 15), day_count=DayCount.ACT_ACT_ICMA))
    # 97 actual days vs notional period 15 Dec 2023 -> 15 Jun 2024 (183 days), freq 2
    assert short.periods[0].year_fraction(DayCount.ACT_ACT_ICMA, 2) == Fraction(97, 2 * 183)
    long_ = build_schedule(
        mk(D(2024, 3, 10), D(2026, 6, 15), day_count=DayCount.ACT_ACT_ICMA, stub=StubRule.LONG)
    )
    assert long_.periods[0].year_fraction(DayCount.ACT_ACT_ICMA, 2) == Fraction(97, 2 * 183) + Fraction(1, 2)
    # regular period is exactly 1/freq under ICMA, always
    assert short.periods[1].year_fraction(DayCount.ACT_ACT_ICMA, 2) == Fraction(1, 2)


def test_maturity_shorter_than_one_period():
    b = mk(D(2024, 1, 1), D(2024, 3, 1))
    s = build_schedule(b)
    assert len(s.periods) == 1 and s.periods[0].is_stub
    assert len(s.cashflows()) == 2


def test_issue_on_regular_date_has_no_stub():
    s = build_schedule(mk(D(2024, 12, 15), D(2026, 6, 15)))
    assert not any(p.is_stub for p in s.periods) and len(s.periods) == 3


# ---- Month-end & leap handling --------------------------------------------
def test_eom_rule_rolls_to_month_end():
    b = mk(D(2024, 1, 1), D(2025, 2, 28), eom=True)
    assert bounds(build_schedule(b)) == [D(2024, 1, 1), D(2024, 2, 29), D(2024, 8, 31), D(2025, 2, 28)]


def test_no_eom_keeps_day_28():
    b = mk(D(2024, 1, 1), D(2025, 2, 28), eom=False)
    assert bounds(build_schedule(b)) == [D(2024, 1, 1), D(2024, 2, 28), D(2024, 8, 28), D(2025, 2, 28)]


def test_leap_day_maturity():
    b = mk(D(2023, 1, 1), D(2024, 2, 29), eom=False)
    assert bounds(build_schedule(b)) == [D(2023, 1, 1), D(2023, 2, 28), D(2023, 8, 29), D(2024, 2, 29)]


# ---- Pay-date adjustment ---------------------------------------------------
def test_pay_dates_adjusted_but_accrual_unadjusted():
    b = mk(D(2024, 6, 15), D(2025, 6, 15), bdc=B.FOLLOWING)
    p = build_schedule(b).periods[0]
    assert p.accrual_end == D(2024, 12, 15) and p.pay_date == D(2024, 12, 16)  # Sun -> Mon


# ---- Zero coupon -----------------------------------------------------------
def test_zero_coupon():
    b = Bond(D(2024, 1, 1), D(2027, 1, 1), 0, 0, calendar=WE)
    s = build_schedule(b)
    assert s.periods == () and [f.kind for f in s.cashflows()] == ["principal"]
    assert Bond(D(2024, 1, 1), D(2027, 1, 1), 0, 2, calendar=WE).is_zero_coupon


# ---- Future cash flows / settlement ---------------------------------------
def test_settlement_on_coupon_date_excludes_that_coupon():
    s = build_schedule(mk(D(2024, 6, 15), D(2026, 6, 15)))
    on = s.future_cashflows(D(2024, 12, 15))
    assert len(on) == 3 + 1 and on[0].period_index == 1
    day_before = s.future_cashflows(D(2024, 12, 14))
    assert len(day_before) == 5 and day_before[0].period_index == 0


def test_cache_returns_same_object_for_equal_term_sheets():
    a, b = mk(D(2024, 6, 15), D(2030, 6, 15)), mk(D(2024, 6, 15), D(2030, 6, 15))
    assert build_schedule(a) is build_schedule(b)


# ---- Property tests --------------------------------------------------------
@settings(max_examples=300, deadline=None)
@given(
    issue=st.dates(min_value=D(2000, 1, 1), max_value=D(2040, 12, 31)),
    tenor_days=st.integers(1, 365 * 40),
    freq=st.sampled_from([1, 2, 4, 12]),
    stub=st.sampled_from(list(StubRule)),
    eom=st.booleans(),
    bdc=st.sampled_from(list(B)),
    dc=st.sampled_from(list(DayCount)),
)
def test_schedule_structure_invariants(issue, tenor_days, freq, stub, eom, bdc, dc):
    from datetime import timedelta

    mat = issue + timedelta(days=tenor_days)
    b = Bond(issue, mat, "0.07", freq, stub=stub, eom=eom, bdc=bdc, day_count=dc,
             calendar=Calendar.india())
    s = build_schedule(b)
    bs = bounds(s)
    assert bs[0] == issue and bs[-1] == mat
    assert all(x < y for x, y in zip(bs, bs[1:]))                 # strictly increasing, contiguous
    step = 12 // freq
    for i, p in enumerate(s.periods):
        assert p.pay_date >= p.accrual_end or bdc is B.PRECEDING or bdc is B.MODIFIED_FOLLOWING
        if bdc is not B.UNADJUSTED:
            assert b.calendar.is_business_day(p.pay_date)
        length = (p.accrual_end - p.accrual_start).days
        if not p.is_stub:
            assert 28 * step <= length <= 31 * step
        elif stub is StubRule.SHORT:
            assert length <= 31 * step
        else:
            assert length <= 62 * step
        assert s.coupon_amount(p) >= 0
        if not dc.value.startswith("30"):
            assert s.coupon_amount(p) > 0  # 30/360 can legitimately give 0 days (30th -> 31st)
    # amounts are finite & the final flow is principal
    assert s.cashflows()[-1].amount == b.face
