import json
from datetime import date, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from bondengine.conventions import BusinessDayConvention as B, Calendar, DayCount
from bondengine.instruments import Bond
from bondengine.numeric import PREC
from bondengine.pricing import (build_timeline, accrued_interest, clean_price_exact, clean_price_float,
                                dirty_price_exact, dirty_price_float, risk_measures,
                                yield_from_clean, yield_from_dirty)
from bondengine.schedule import build_schedule

D = date
WE = Calendar.weekends_only()
DCMAP = {"30/360 US": DayCount.THIRTY_360_US, "30E/360": DayCount.THIRTY_E_360,
         "ACT/ACT ICMA": DayCount.ACT_ACT_ICMA}


def plain(issue, mat, rate, freq=2, **kw):
    kw.setdefault("bdc", B.UNADJUSTED)
    kw.setdefault("calendar", WE)
    return Bond(issue, mat, rate, freq, **kw)


# ---------------- published reference values (Microsoft Excel docs) ---------------------------
EXCEL_BOND = plain(D(2007, 11, 15), D(2017, 11, 15), "0.0575")


def test_excel_price_documentation_example():
    # Excel PRICE(15-Feb-2008, 15-Nov-2017, 5.75%, 6.5%, 100, 2, 0) = 94.63436162
    assert float(clean_price_exact(EXCEL_BOND, D(2008, 2, 15), "0.065")) == pytest.approx(94.63436162, abs=1e-8)
    assert accrued_interest(EXCEL_BOND, D(2008, 2, 15)) == Decimal("1.4375")


def test_excel_yield_documentation_example():
    b = plain(D(2007, 11, 15), D(2016, 11, 15), "0.0575")
    # Excel YIELD(15-Feb-2008, 15-Nov-2016, 5.75%, 95.04287, 100, 2, 0) = 0.065 (6.5%)
    assert yield_from_clean(b, D(2008, 2, 15), 95.04287) == pytest.approx(0.065, abs=1e-7)


# ---------------- independent oracle: QuantLib (reference JSON, see tools/) -------------------
CASES = json.loads((Path(__file__).parent / "data" / "ql_reference.json").read_text())


def _bond(c):
    return plain(D.fromisoformat(c["issue"]), D.fromisoformat(c["maturity"]), str(c["coupon"]),
                 c["freq"], day_count=DCMAP[c["dc"]], eom=c["eom"])


def _has_irregular_30_360_period(b, settle):
    """True if any remaining regular period is not exactly 1/f under the day count
    (the 30/360 Feb/month-end quirk)."""
    return any(
        (not p.is_stub) and p.year_fraction(b.day_count, b.frequency) != Fraction(1, b.frequency)
        for p in build_schedule(b).periods if p.accrual_end > settle
    )


@pytest.mark.parametrize("c", CASES, ids=lambda c: f"{c['dc']}-{c['freq']}-{c['issue']}-{c['settle']}")
def test_matches_quantlib(c):
    b, s = _bond(c), D.fromisoformat(c["settle"])
    assert float(accrued_interest(b, s)) == pytest.approx(c["accrued"], abs=1e-10)
    if _has_irregular_30_360_period(b, s):
        # KNOWN, DOCUMENTED divergence: QuantLib discounts with accumulated 30/360 year
        # fractions (88/90/182-day "periods" around Feb & month-ends); we use the street/ISMA/
        # Excel-PRICE convention of uniform coupon periods. Bound the gap, don't hide it.
        assert abs(clean_price_float(b, s, c["ytm"]) - c["clean"]) < 0.25
        return
    assert clean_price_float(b, s, c["ytm"]) == pytest.approx(c["clean"], abs=1e-9)
    r = risk_measures(b, s, c["ytm"])
    assert r.modified == pytest.approx(c["mod_dur"], abs=1e-9)
    assert r.macaulay == pytest.approx(c["mac_dur"], abs=1e-9)
    assert r.convexity == pytest.approx(c["convexity"], abs=1e-7)


def test_known_divergence_set_is_small_and_explained():
    n = sum(_has_irregular_30_360_period(_bond(c), D.fromisoformat(c["settle"])) for c in CASES)
    assert 0 < n <= len(CASES) * 0.1


# ---------------- core invariants -------------------------------------------------------------
def test_par_price_at_coupon_rate_on_coupon_date_is_exact():
    b = plain(D(2024, 6, 15), D(2034, 6, 15), "0.0725")
    assert abs(clean_price_exact(b, b.issue_date, "0.0725") - 100) < Decimal("1e-40")
    mid = D(2026, 12, 15)  # a coupon date
    assert abs(clean_price_exact(b, mid, "0.0725") - 100) < Decimal("1e-40")
    assert accrued_interest(b, mid) == 0


def test_clean_plus_accrued_is_dirty():
    s = D(2012, 2, 20)
    with localcontext(prec=PREC):  # the test's own arithmetic must be as precise as the engine's
        total = clean_price_exact(EXCEL_BOND, s, "0.07") + accrued_interest(EXCEL_BOND, s)
        assert abs(total - dirty_price_exact(EXCEL_BOND, s, "0.07")) < Decimal("1e-45")


def test_price_continuous_across_coupon_date():
    b = plain(D(2024, 6, 15), D(2034, 6, 15), "0.0725")
    before = float(dirty_price_exact(b, D(2026, 12, 14), "0.06"))
    after = float(dirty_price_exact(b, D(2026, 12, 15), "0.06")) + 3.625  # coupon paid out
    assert before == pytest.approx(after, abs=0.02)  # one day of carry, not a jump


def test_zero_coupon_price():
    b = Bond(D(2024, 1, 1), D(2027, 1, 1), 0, 0, day_count=DayCount.ACT_ACT_ISDA, calendar=WE)
    p = clean_price_exact(b, D(2024, 1, 1), "0.08")
    assert float(p) == pytest.approx(100 / 1.08**3, abs=1e-3)  # 3y, annual compounding
    assert accrued_interest(b, D(2025, 6, 1)) == 0
    assert yield_from_clean(b, D(2024, 1, 1), float(p)) == pytest.approx(0.08, abs=1e-9)


def test_zero_coupon_icma_rejected():
    b = Bond(D(2024, 1, 1), D(2027, 1, 1), 0, 0, day_count=DayCount.ACT_ACT_ICMA, calendar=WE)
    with pytest.raises(ValueError):
        clean_price_float(b, D(2024, 1, 1), 0.05)


def test_settlement_bounds_enforced():
    with pytest.raises(ValueError):
        clean_price_float(EXCEL_BOND, D(2007, 1, 1), 0.05)
    with pytest.raises(ValueError):
        clean_price_float(EXCEL_BOND, D(2017, 11, 15), 0.05)


@pytest.mark.parametrize("y", [-0.20, -0.02, 0.0, 0.0001, 0.065, 0.5, 1.5, 9.0])
def test_extreme_yields_round_trip(y):
    s = D(2012, 3, 3)
    p = clean_price_float(EXCEL_BOND, s, y)
    assert p > 0 and p == p and p != float("inf")
    assert yield_from_clean(EXCEL_BOND, s, p) == pytest.approx(y, abs=1e-9)


def test_negative_yield_beyond_domain_raises():
    with pytest.raises(ValueError):
        dirty_price_float(EXCEL_BOND, D(2012, 3, 3), -2.5)  # 1 + y/2 < 0


def test_stub_bond_priced_and_round_trips():
    b = plain(D(2024, 3, 10), D(2026, 6, 15), "0.08", day_count=DayCount.ACT_ACT_ICMA)
    s = D(2024, 4, 20)
    p = clean_price_float(b, s, 0.07)
    assert yield_from_clean(b, s, p) == pytest.approx(0.07, abs=1e-10)


def test_float_path_matches_exact_path():
    for y in ("0.01", "0.065", "0.2"):
        e = float(dirty_price_exact(EXCEL_BOND, D(2012, 2, 20), y))
        f = dirty_price_float(EXCEL_BOND, D(2012, 2, 20), float(y))
        assert f == pytest.approx(e, rel=1e-13)


# ---------------- risk cross-checks (analytic vs finite difference) ---------------------------
def test_duration_convexity_vs_finite_difference():
    s, y, h = D(2012, 2, 20), 0.065, 1e-5
    r = risk_measures(EXCEL_BOND, s, y)
    p = lambda yy: dirty_price_float(EXCEL_BOND, s, yy)  # noqa: E731
    d1 = (p(y + h) - p(y - h)) / (2 * h)
    d2 = (p(y + h) - 2 * p(y) + p(y - h)) / h**2
    assert r.modified == pytest.approx(-d1 / p(y), rel=1e-7)
    assert r.convexity == pytest.approx(d2 / p(y), rel=1e-4)
    assert r.dv01 == pytest.approx(-d1 * 1e-4, rel=1e-7)
    assert r.modified == pytest.approx(r.macaulay / (1 + y / 2), rel=1e-12)
    # second-order price approximation: dP ~ -D*dy*P + 0.5*C*dy^2*P
    dy = 0.001
    approx = p(y) * (1 - r.modified * dy + 0.5 * r.convexity * dy**2)
    assert p(y + dy) == pytest.approx(approx, rel=1e-6)


def test_zero_coupon_macaulay_equals_maturity():
    b = Bond(D(2024, 1, 1), D(2029, 1, 1), 0, 0, day_count=DayCount.ACT_ACT_ISDA, calendar=WE)
    r = risk_measures(b, D(2024, 1, 1), 0.07)
    assert r.macaulay == pytest.approx(5.0, abs=1e-12)


# ---------------- property tests --------------------------------------------------------------
bond_strategy = st.builds(
    lambda issue, tenor, freq, rate, dc, stub, eom: Bond(
        issue, issue + timedelta(days=tenor), rate, freq, day_count=dc, bdc=B.UNADJUSTED,
        calendar=WE, eom=eom),
    issue=st.dates(min_value=D(2005, 1, 1), max_value=D(2035, 12, 31)),
    tenor=st.integers(120, 365 * 30),
    freq=st.sampled_from([1, 2, 4, 12]),
    rate=st.decimals(min_value="0.001", max_value="0.20", places=4),
    dc=st.sampled_from(list(DayCount)),
    stub=st.just(None),
    eom=st.booleans(),
)


@settings(max_examples=250, deadline=None)
@given(b=bond_strategy, frac=st.floats(0, 0.999), y=st.floats(-0.05, 1.0))
def test_price_properties(b, frac, y):
    s = b.issue_date + timedelta(days=int((b.maturity_date - b.issue_date).days * frac))
    r = risk_measures(b, s, y)
    for v in (r.dirty, r.macaulay, r.modified, r.convexity, r.dv01):
        assert v == v and abs(v) != float("inf")
    assert r.convexity >= 0 and r.macaulay >= 0
    p = clean_price_float(b, s, y)
    if build_timeline(b, s).tau_f.max() > 0:
        # With zero remaining time (30 vs 31 March in 30/360) price is flat in y and duration is 0:
        # strictness and identifiability only hold when some time remains.
        assert r.convexity > 0 and r.macaulay > 0
        assert dirty_price_float(b, s, y + 0.01) < dirty_price_float(b, s, y)   # strictly decreasing
        if p > 1e-6:
            assert yield_from_clean(b, s, p) == pytest.approx(y, abs=1e-9)    # round trip
    # clean + accrued == dirty (float path), accrued bounded by one coupon
    assert p + float(accrued_interest(b, s)) == pytest.approx(r.dirty, rel=1e-12)


def test_zero_length_30_360_period_prices_without_error():
    # 30 Jan -> 31 Jan is 0 days under 30/360: previously ZeroDivisionError in the timeline
    b = plain(D(2000, 1, 30), D(2000, 1, 31), "0.07", 1, day_count=DayCount.THIRTY_360_US)
    p = clean_price_float(b, D(2000, 1, 30), 0.05)
    assert p == pytest.approx(100.0) and accrued_interest(b, D(2000, 1, 30)) == 0


def test_zero_remaining_time_means_yield_is_not_identified():
    # 30 Mar vs 31 Mar are the same 30/360 day: no time remains, price is flat in yield, duration 0.
    b = plain(D(2005, 1, 1), D(2006, 3, 31), "0.001", 1, eom=False)
    s = D(2006, 3, 30)
    assert build_timeline(b, s).tau_f.tolist() == [0.0]
    assert dirty_price_float(b, s, 0.02) == dirty_price_float(b, s, 0.9) == pytest.approx(100.1)
    r = risk_measures(b, s, 0.05)
    assert r.macaulay == 0.0 and r.modified == 0.0 and r.convexity == 0.0
    with pytest.raises(ValueError, match="not identified"):     # previously returned an arbitrary -0.5
        yield_from_dirty(b, s, 100.1)
