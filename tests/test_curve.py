from datetime import date

import numpy as np
import pytest
from hypothesis import given, settings, strategies as st

from bondengine.batch import (build_portfolio, clean_price_curve as clean_curve_batch,
                              dirty_price_curve as dirty_curve_batch)
from bondengine.conventions import BusinessDayConvention as B, Calendar, DayCount
from bondengine.instruments import Bond
from bondengine.market import YieldCurve
from bondengine.pricing import (accrued_interest, build_timeline, clean_price_curve,
                                dirty_price_curve, z_spread)
from bondengine.sampledata import random_universe
from bondengine.schedule import build_schedule

D = date
WE = Calendar.weekends_only()
CURVE = YieldCurve((0.5, 1, 2, 5, 10), (0.065, 0.066, 0.068, 0.071, 0.074))
T = np.array([0.0, 0.1, 0.5, 0.75, 1, 1.5, 2, 3.7, 5, 7, 10, 15, 40])


# ------------------------------------------------------------------ curve maths
@pytest.mark.parametrize("method", ["loglinear_df", "linear_zero"])
def test_flat_curve_is_exponential_everywhere(method):
    c = YieldCurve((1, 5, 10), (0.05, 0.05, 0.05), method)
    np.testing.assert_allclose(c.discount_factor(T), np.exp(-0.05 * T), rtol=1e-14)


@pytest.mark.parametrize("method", ["loglinear_df", "linear_zero"])
def test_nodes_reproduced_and_df_at_zero_is_one(method):
    c = YieldCurve(CURVE.tenors, CURVE.zero_rates, method)
    np.testing.assert_allclose(c.discount_factor(c.tenors), np.exp(-np.array(c.zero_rates) * np.array(c.tenors)), rtol=1e-14)
    assert float(c.discount_factor(0.0)) == 1.0
    np.testing.assert_allclose(c.zero_rate(np.array(c.tenors)), c.zero_rates, rtol=1e-12)
    assert float(c.zero_rate(0.0)) == c.zero_rates[0]


def test_loglinear_forwards_are_piecewise_constant():
    T1, T2 = 2.0, 5.0
    z1, z2 = 0.068, 0.071
    fwd_nodes = (z2 * T2 - z1 * T1) / (T2 - T1)
    for a, b in [(2.0, 5.0), (2.5, 3.0), (3.9, 4.8)]:
        assert CURVE.forward_rate(a, b) == pytest.approx(fwd_nodes, rel=1e-12)


def test_flat_extrapolation_beyond_ends():
    assert float(CURVE.zero_rate(30.0)) == pytest.approx(0.074, rel=1e-12)
    assert float(CURVE.zero_rate(0.1)) == pytest.approx(0.065, rel=1e-12)


def test_spread_and_shift_semantics():
    t = np.array([0.5, 3.0, 12.0])
    np.testing.assert_allclose(CURVE.discount_factor(t, 0.01), CURVE.discount_factor(t) * np.exp(-0.01 * t), rtol=1e-14)
    sh = CURVE.shifted(25)
    np.testing.assert_allclose(sh.discount_factor(t), CURVE.discount_factor(t, 0.0025), rtol=1e-13)  # parallel shift == spread
    assert (sh.discount_factor(t) < CURVE.discount_factor(t)).all()


def test_df_decreasing_for_positive_rates():
    df = CURVE.discount_factor(np.linspace(0, 40, 2001))
    assert (np.diff(df) < 0).all()


@pytest.mark.parametrize("bad", [
    dict(tenors=(1, 1), zero_rates=(0.05, 0.05)), dict(tenors=(2, 1), zero_rates=(0.05, 0.05)),
    dict(tenors=(0, 1), zero_rates=(0.05, 0.05)), dict(tenors=(1, 2), zero_rates=(0.05,)),
    dict(tenors=(), zero_rates=()), dict(tenors=(1, 2), zero_rates=(0.05, float("nan"))),
    dict(tenors=(1, 2), zero_rates=(0.05, 0.06), method="cubic"),
])
def test_curve_validation(bad):
    with pytest.raises(ValueError):
        YieldCurve(**bad)


def test_negative_or_nan_time_rejected():
    with pytest.raises(ValueError):
        CURVE.discount_factor(-0.1)
    with pytest.raises(ValueError):
        CURVE.discount_factor(np.nan)


# ------------------------------------------------------------------ pricing on a curve
BOND = Bond(D(2024, 6, 15), D(2034, 6, 15), "0.0725", 2, calendar=Calendar.india())
SETTLE = D(2025, 3, 3)


def test_matches_independent_cashflow_by_cashflow_calculation():
    flat = YieldCurve((1.0,), (0.06,))
    expect = 0.0
    for cf in build_schedule(BOND).future_cashflows(SETTLE):      # exact amounts + adjusted pay dates
        t = max(0, (cf.pay_date - SETTLE).days) / 365.0
        expect += float(cf.amount) * np.exp(-0.06 * t)
    assert dirty_price_curve(BOND, SETTLE, flat) == pytest.approx(expect, rel=1e-13)


def test_zero_coupon_on_curve_is_principal_times_df():
    z = Bond(D(2024, 1, 1), D(2029, 1, 1), 0, 0, day_count=DayCount.ACT_ACT_ISDA, bdc=B.UNADJUSTED, calendar=WE)
    t = (D(2029, 1, 1) - D(2024, 1, 1)).days / 365.0
    assert dirty_price_curve(z, D(2024, 1, 1), CURVE) == pytest.approx(100 * float(CURVE.discount_factor(t)), rel=1e-13)


def test_clean_plus_accrued_and_zero_spread_identity():
    assert clean_price_curve(BOND, SETTLE, CURVE) + float(accrued_interest(BOND, SETTLE)) == pytest.approx(
        dirty_price_curve(BOND, SETTLE, CURVE), rel=1e-13)
    assert dirty_price_curve(BOND, SETTLE, CURVE, 0.0) == dirty_price_curve(BOND, SETTLE, CURVE)


def test_price_strictly_decreasing_in_spread_and_curve_shift():
    ps = [dirty_price_curve(BOND, SETTLE, CURVE, s) for s in (-0.02, 0.0, 0.01, 0.05)]
    assert all(a > b for a, b in zip(ps, ps[1:]))
    assert dirty_price_curve(BOND, SETTLE, CURVE.shifted(1)) < dirty_price_curve(BOND, SETTLE, CURVE)


@pytest.mark.parametrize("s", [-0.03, 0.0, 0.0123, 0.2, 1.5])
def test_z_spread_round_trip(s):
    p = dirty_price_curve(BOND, SETTLE, CURVE, s)
    assert z_spread(BOND, SETTLE, CURVE, p) == pytest.approx(s, abs=1e-12)


def test_z_spread_rejects_nonpositive_price():
    with pytest.raises(ValueError):
        z_spread(BOND, SETTLE, CURVE, -1.0)


def test_payment_before_settlement_is_floored_at_zero_time():
    # Preceding convention moves a Sunday 15-Dec-2024 coupon to Fri 13-Dec, before a 14-Dec settlement
    b = Bond(D(2024, 6, 15), D(2026, 6, 15), "0.08", 2, bdc=B.PRECEDING, calendar=WE)
    s = D(2024, 12, 14)
    assert build_timeline(b, s).pay_t_f[0] == 0.0
    assert np.isfinite(dirty_price_curve(b, s, CURVE))


# ------------------------------------------------------------------ batch parity
def test_batch_curve_pricing_matches_scalar():
    bonds, sett, _ = random_universe(250, seed=21)
    pf = build_portfolio(bonds, sett)
    spreads = np.random.default_rng(5).uniform(-0.01, 0.06, len(bonds))
    got, got_c = dirty_curve_batch(pf, CURVE, spreads), clean_curve_batch(pf, CURVE, spreads)
    ref = np.array([dirty_price_curve(b, s, CURVE, z) for b, s, z in zip(bonds, sett, spreads)])
    np.testing.assert_allclose(got, ref, rtol=1e-13)
    np.testing.assert_allclose(got_c, got - pf.accrued, rtol=1e-13)
    assert dirty_curve_batch(pf, CURVE, 0.0).tobytes() == dirty_curve_batch(pf, CURVE).tobytes()


def test_batch_curve_pricing_isolates_invalid_rows():
    pf = build_portfolio([BOND, BOND], [SETTLE, D(2040, 1, 1)])
    out = dirty_curve_batch(pf, CURVE, 0.01)
    assert np.isfinite(out[0]) and np.isnan(out[1])


@settings(max_examples=80, deadline=None)
@given(
    n=st.integers(1, 6), z0=st.floats(-0.01, 0.12), slope=st.floats(-0.01, 0.08),
    method=st.sampled_from(["loglinear_df", "linear_zero"]), s=st.floats(-0.02, 0.3),
    seed=st.integers(0, 1000),
)
def test_random_curves_price_finite_positive_and_monotone(n, z0, slope, method, s, seed):
    tenors = tuple(np.cumsum(np.random.default_rng(seed).uniform(0.3, 4, n)))
    curve = YieldCurve(tenors, tuple(z0 + slope * np.sqrt(np.array(tenors))), method)
    bonds, sett, _ = random_universe(5, seed)
    for b, st_ in zip(bonds, sett):
        p = dirty_price_curve(b, st_, curve, s)
        assert np.isfinite(p) and p > 0
        assert dirty_price_curve(b, st_, curve, s + 0.01) < p
