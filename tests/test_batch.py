from datetime import date, timedelta

import numpy as np
import pytest
from hypothesis import given, settings, strategies as st

from bondengine.batch import (build_portfolio, clean_price, dirty_price, has_time, risk, solve_yield,
                              solve_yield_from_clean)
from bondengine.conventions import BusinessDayConvention as B, Calendar, DayCount
from bondengine.instruments import Bond, StubRule
from bondengine.sampledata import random_universe
from bondengine.pricing import (dirty_price_exact, dirty_price_float, risk_measures,
                                yield_from_dirty)

D = date
WE = Calendar.weekends_only()


@pytest.fixture(scope="module")
def uni():
    bonds, sett, ys = random_universe(400)
    return bonds, sett, ys, build_portfolio(bonds, sett)


# ---------------- numerical parity with the scalar / exact reference paths --------------------
def test_to_decimal_accepts_numpy_floats():
    from decimal import Decimal
    from bondengine.numeric import to_decimal
    assert to_decimal(np.float64(0.1)) == Decimal("0.1")   # regression: repr() is 'np.float64(0.1)'


def test_dirty_price_parity_with_exact_decimal_path(uni):
    bonds, sett, ys, pf = uni
    got = dirty_price(pf, ys)
    exact = np.array([float(dirty_price_exact(b, s, float(y))) for b, s, y in zip(bonds, sett, ys)])
    np.testing.assert_allclose(got, exact, rtol=1e-12, atol=0)


def test_dirty_price_parity_with_scalar_float_path(uni):
    bonds, sett, ys, pf = uni
    got = dirty_price(pf, ys)
    ref = np.array([dirty_price_float(b, s, y) for b, s, y in zip(bonds, sett, ys)])
    np.testing.assert_allclose(got, ref, rtol=1e-13, atol=0)


def test_risk_parity(uni):
    bonds, sett, ys, pf = uni
    r = risk(pf, ys)
    ref = [risk_measures(b, s, y) for b, s, y in zip(bonds, sett, ys)]
    for name in ("dirty", "macaulay", "modified", "convexity", "dv01"):
        np.testing.assert_allclose(getattr(r, name), [getattr(x, name) for x in ref], rtol=1e-12)


def test_yield_solver_parity_and_round_trip(uni):
    bonds, sett, ys, pf = uni
    prices = dirty_price(pf, ys)
    sol = solve_yield(pf, prices)
    np.testing.assert_allclose(sol, ys, atol=1e-9)           # round trip
    ref = np.array([yield_from_dirty(b, s, p) for b, s, p in zip(bonds, sett, prices)])
    np.testing.assert_allclose(sol, ref, atol=1e-9)           # == scalar Brent


def test_clean_and_dirty_consistent(uni):
    _, _, ys, pf = uni
    np.testing.assert_allclose(clean_price(pf, ys) + pf.accrued, dirty_price(pf, ys), rtol=1e-13)
    np.testing.assert_allclose(solve_yield_from_clean(pf, clean_price(pf, ys)), ys, atol=1e-9)


# ---------------- structural invariants ---------------------------------------------------------
def test_bitwise_deterministic_and_order_invariant(uni):
    bonds, sett, ys, pf = uni
    a, b = dirty_price(pf, ys), dirty_price(pf, ys)
    assert a.tobytes() == b.tobytes()
    perm = np.random.default_rng(1).permutation(len(bonds))
    pf2 = build_portfolio([bonds[i] for i in perm], [sett[i] for i in perm])
    assert dirty_price(pf2, ys[perm]).tobytes() == a[perm].tobytes()


def test_monotone_decreasing_in_yield(uni):
    _, _, ys, pf = uni
    t = has_time(pf)                      # rows with zero remaining time are flat in y by construction
    assert (dirty_price(pf, ys + 0.005) < dirty_price(pf, ys))[t].all()
    r = risk(pf, ys)
    assert (r.convexity[t] > 0).all() and (r.macaulay[t] > 0).all() and (r.convexity >= 0).all()


def test_zero_remaining_time_row_is_nan_in_yield_solve_and_does_not_poison_batch():
    z = Bond(D(2005, 1, 1), D(2006, 3, 31), "0.001", 1, bdc=B.UNADJUSTED, calendar=WE, eom=False)
    ok = Bond(D(2020, 1, 15), D(2030, 1, 15), "0.07", 2, bdc=B.UNADJUSTED, calendar=WE)
    pf = build_portfolio([z, ok], [D(2006, 3, 30), D(2024, 3, 1)])
    assert list(has_time(pf)) == [False, True]
    p = dirty_price(pf, np.array([0.05, 0.06]))
    sol = solve_yield(pf, p)
    assert np.isnan(sol[0]) and sol[1] == pytest.approx(0.06, abs=1e-10)


def test_take_gathers_rows_with_repetition(uni):
    bonds, sett, ys, pf = uni
    idx = np.array([5, 5, 0, 399, 5, 17])
    sub = pf.take(idx)
    np.testing.assert_array_equal(dirty_price(sub, ys[idx]), dirty_price(pf, ys)[idx])
    assert sub.n == len(idx)


def test_failure_isolation_no_poison_pill():
    good = Bond(D(2020, 1, 15), D(2030, 1, 15), "0.07", 2, bdc=B.UNADJUSTED, calendar=WE)
    pf = build_portfolio([good, good, good], [D(2024, 3, 1), D(2031, 1, 1), D(2019, 1, 1)])
    out = dirty_price(pf, np.array([0.06, 0.06, 0.06]))
    assert np.isfinite(out[0]) and np.isnan(out[1]) and np.isnan(out[2])
    assert list(pf.valid) == [True, False, False] and "settlement" in pf.errors[1]
    ref = dirty_price_float(good, D(2024, 3, 1), 0.06)
    assert out[0] == pytest.approx(ref, rel=1e-13)
    assert np.isnan(risk(pf, np.array([0.06] * 3)).modified[1:]).all()
    assert np.isnan(solve_yield(pf, out)[1:]).all() and np.isfinite(solve_yield(pf, out)[0])


def test_out_of_domain_yield_and_bad_price_are_nan_not_errors():
    b = Bond(D(2020, 1, 15), D(2030, 1, 15), "0.07", 2, bdc=B.UNADJUSTED, calendar=WE)
    pf = build_portfolio([b, b, b], D(2024, 3, 1))
    out = dirty_price(pf, np.array([-2.5, np.nan, 0.05]))     # 1 + y/2 <= 0, NaN, ok
    assert np.isnan(out[0]) and np.isnan(out[1]) and np.isfinite(out[2])
    sol = solve_yield(pf, np.array([-5.0, 0.0, out[2]]))      # non-positive prices
    assert np.isnan(sol[0]) and np.isnan(sol[1]) and sol[2] == pytest.approx(0.05, abs=1e-10)


def test_empty_and_singleton_batches():
    pf = build_portfolio([], [])
    assert dirty_price(pf, np.array([])).shape == (0,)
    z = Bond(D(2024, 1, 1), D(2027, 1, 1), 0, 0, day_count=DayCount.ACT_ACT_ISDA, calendar=WE)
    pf = build_portfolio([z], D(2024, 1, 1))
    p = dirty_price(pf, np.array([0.08]))
    assert p[0] == pytest.approx(100 / 1.08**3, abs=1e-2)
    assert solve_yield(pf, p)[0] == pytest.approx(0.08, abs=1e-10)


def test_shape_mismatch_rejected(uni):
    _, _, ys, pf = uni
    with pytest.raises(ValueError):
        dirty_price(pf, ys[:-1])
    with pytest.raises(ValueError):
        build_portfolio([], [D(2024, 1, 1)])


@settings(max_examples=60, deadline=None)
@given(seed=st.integers(0, 10_000), n=st.integers(1, 25))
def test_parity_property(seed, n):
    bonds, sett, ys = random_universe(n, seed)
    pf = build_portfolio(bonds, sett)
    exact = np.array([float(dirty_price_exact(b, s, float(y))) for b, s, y in zip(bonds, sett, ys)])
    np.testing.assert_allclose(dirty_price(pf, ys), exact, rtol=1e-12)
    np.testing.assert_allclose(solve_yield(pf, dirty_price(pf, ys)), ys, atol=1e-8)
