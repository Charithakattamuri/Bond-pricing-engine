from datetime import date

import numpy as np
import pytest

from bondengine.batch import build_portfolio
from bondengine.conventions import Calendar
from bondengine.demand import (ConstantElasticityDemand, LogisticDemand, demand_response_batch,
                               fit_constant_elasticity, yield_shock_demand)
from bondengine.instruments import Bond
from bondengine.pricing import clean_price_float
from bondengine.sampledata import random_universe

D = date
BOND = Bond(D(2024, 6, 15), D(2034, 6, 15), "0.0725", 2, calendar=Calendar.india())
SETTLE = D(2025, 3, 3)
CE = ConstantElasticityDemand(q0=1e6, p0=100.0, eps=1.5)
LG = LogisticDemand(q_max=1e6, k=0.3, p50=100.0)


def fd_elasticity(model, p, h=1e-4):
    """d ln Q / d ln P by central difference in log space (robust where Q or e is tiny)."""
    lo, hi = p * (1 - h), p * (1 + h)
    return (np.log(model.quantity(hi)) - np.log(model.quantity(lo))) / (np.log(hi) - np.log(lo))


# ------------------------------------------------------------------ demand models
def test_constant_elasticity_properties():
    assert float(CE.quantity(100.0)) == pytest.approx(1e6)
    assert float(CE.quantity(110.0)) < float(CE.quantity(100.0))                # downward sloping
    for p in (80.0, 100.0, 125.0):
        assert fd_elasticity(CE, p) == pytest.approx(-1.5, rel=1e-8)
        assert float(CE.elasticity(p)) == -1.5
    with pytest.raises(ValueError):
        ConstantElasticityDemand(1, 1, -0.5)


def test_logistic_elasticity_matches_finite_difference():
    assert float(LG.quantity(100.0)) == pytest.approx(5e5)
    for p in (60.0, 95.0, 100.0, 104.0, 130.0):
        assert fd_elasticity(LG, p) == pytest.approx(float(LG.elasticity(p)), rel=1e-5)
    assert float(LG.quantity(500.0)) >= 0 and np.isfinite(LG.quantity(1e6))     # no overflow at extremes


def test_logistic_revenue_maximiser_has_unit_elasticity_and_is_a_maximum():
    p_star = LG.revenue_maximizing_price()
    assert float(LG.elasticity(p_star)) == pytest.approx(-1.0, abs=1e-9)
    grid = np.linspace(1, 300, 300_000)
    assert p_star == pytest.approx(grid[np.argmax(LG.revenue(grid))], abs=2e-3)
    assert LG.revenue(p_star) > LG.revenue(p_star - 1) and LG.revenue(p_star) > LG.revenue(p_star + 1)


# ------------------------------------------------------------------ calibration
def test_fit_recovers_known_elasticity_within_its_standard_error():
    rng = np.random.default_rng(0)
    P = rng.uniform(90, 110, 400)
    Q = 1e6 * (P / 100) ** -1.8 * np.exp(rng.normal(0, 0.05, P.size))
    f = fit_constant_elasticity(P, Q)
    assert abs(f.eps - 1.8) < 3 * f.se_eps and f.se_eps > 0 and f.r2 > 0.5 and f.n == 400
    m = f.model(P)
    assert m.eps == f.eps and float(m.quantity(m.p0)) == pytest.approx(m.q0)


def test_fit_exact_data_has_zero_error():
    P = np.array([90.0, 95, 100, 105, 110])
    f = fit_constant_elasticity(P, 3e5 * P**-2.2)
    assert f.eps == pytest.approx(2.2, abs=1e-12) and f.se_eps < 1e-9 and f.r2 == pytest.approx(1.0)


@pytest.mark.parametrize("P,Q", [([1, 2], [1, 2]), ([1, 2, 3], [1, 2]), ([1, 2, 0], [1, 2, 3]),
                                 ([1, 2, 3], [1, -2, 3]), ([5, 5, 5], [1, 2, 3]), ([1, 2, np.nan], [1, 2, 3])])
def test_fit_rejects_bad_input(P, Q):
    with pytest.raises(ValueError):
        fit_constant_elasticity(P, Q)


# ------------------------------------------------------------------ yield shock -> price -> demand
def test_yield_up_price_down_demand_up_and_exact_consistency():
    r = yield_shock_demand(BOND, SETTLE, 0.07, 0.001, CE)
    assert r.clean1 < r.clean0 and r.pct_price < 0 and r.pct_demand > 0
    assert r.clean1 == pytest.approx(clean_price_float(BOND, SETTLE, 0.071), rel=1e-15)
    assert 1 + r.pct_demand == pytest.approx((r.clean1 / r.clean0) ** -1.5, rel=1e-12)
    assert r.price_elasticity_arc == pytest.approx(-1.5, abs=1e-3)               # arc ~ point for constant e
    assert abs(r.pct_price - r.pct_price_duration_approx) < 1e-6                # duration + convexity bridge


def test_first_order_demand_approximation_error_is_second_order():
    e1 = yield_shock_demand(BOND, SETTLE, 0.07, 1e-4, CE)
    e2 = yield_shock_demand(BOND, SETTLE, 0.07, 1e-3, CE)
    assert e1.pct_demand_first_order == pytest.approx(e1.pct_demand, rel=2e-3)
    assert abs(e2.pct_demand - e2.pct_demand_first_order) > 10 * abs(e1.pct_demand - e1.pct_demand_first_order)


def test_yield_elasticity_matches_finite_difference():
    y0, dy = 0.07, 1e-7
    r = yield_shock_demand(BOND, SETTLE, y0, dy, CE)
    assert (r.pct_demand / (dy / y0)) == pytest.approx(r.yield_elasticity_point, rel=1e-4)
    assert r.yield_elasticity_point > 0                                          # higher yield -> more demand


def test_logistic_demand_shock_and_zero_yield_elasticity_is_nan():
    r = yield_shock_demand(BOND, SETTLE, 0.07, 0.002, LG)
    assert r.pct_demand > 0 and r.price_elasticity_point < 0
    assert np.isnan(yield_shock_demand(BOND, SETTLE, 0.0, 0.001, CE).yield_elasticity_point)


def test_nonpositive_clean_price_rejected():
    with pytest.raises(ValueError):
        yield_shock_demand(BOND, SETTLE, 0.07, 50.0, CE)    # price collapses below accrued


# ------------------------------------------------------------------ batch parity
def test_batch_demand_response_matches_scalar():
    bonds, sett, ys = random_universe(120, seed=33)
    ys = np.clip(ys, 0.01, 0.15)
    eps = np.random.default_rng(2).uniform(0.5, 3.0, len(bonds))
    pf = build_portfolio(bonds, sett)
    out = demand_response_batch(pf, ys, 0.0005, eps)
    for i in range(len(bonds)):
        r = yield_shock_demand(bonds[i], sett[i], float(ys[i]), 0.0005, ConstantElasticityDemand(1.0, 100.0, float(eps[i])))
        assert out["pct_demand"][i] == pytest.approx(r.pct_demand, rel=1e-9, abs=1e-12)
        assert out["pct_price"][i] == pytest.approx(r.pct_price, rel=1e-9, abs=1e-12)
        assert out["yield_elasticity"][i] == pytest.approx(r.yield_elasticity_point, rel=1e-9)


def test_batch_demand_response_nan_for_invalid_rows():
    pf = build_portfolio([BOND, BOND], [SETTLE, D(2040, 1, 1)])
    out = demand_response_batch(pf, np.array([0.07, 0.07]), 0.001, 1.5)
    assert np.isfinite(out["pct_demand"][0]) and np.isnan(out["pct_demand"][1])
