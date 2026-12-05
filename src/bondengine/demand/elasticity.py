"""Price elasticity of demand for bonds.

The brief does not define it, so the assumption is explicit:

  *Demand* Q(P) = quantity (face value) investors want to buy at clean price P.
  *Price elasticity*  e(P) = (dQ/dP) (P/Q)           (negative for a normal demand curve)
  *Yield link*        dP/dy = -D_mod * P_dirty        (duration), so a yield shock moves price,
                      and price moves demand:  dQ/Q = e(P) * dP/P_clean
                                                    = -e(P) * D_mod * (P_dirty/P_clean) * dy
  *Yield elasticity*  e_y = (dQ/Q) / (dy/y) = -e(P) * D_mod * (P_dirty/P_clean) * y

Two demand models: constant elasticity Q = q0 (P/p0)^(-eps) and logistic Q = Qmax / (1 + exp(k (P - P50)))
(saturating demand; admits a revenue-maximising price at e = -1). Elasticity can be calibrated
from observed (price, quantity) pairs by log-log OLS with standard errors.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
from scipy.optimize import brentq
from scipy.special import expit

from ..pricing import accrued_interest, clean_price_float, risk_measures


@dataclass(frozen=True)
class ConstantElasticityDemand:
    q0: float
    p0: float
    eps: float        # magnitude, > 0 : e(P) = -eps for every P

    def __post_init__(self):
        if not (self.q0 > 0 and self.p0 > 0 and self.eps > 0):
            raise ValueError("q0, p0 and eps must be positive")

    def quantity(self, p):
        return self.q0 * (np.asarray(p, dtype=float) / self.p0) ** (-self.eps)

    def elasticity(self, p):
        return np.full_like(np.asarray(p, dtype=float), -self.eps)

    def revenue(self, p):
        return np.asarray(p, dtype=float) * self.quantity(p)


@dataclass(frozen=True)
class LogisticDemand:
    q_max: float
    k: float          # steepness per price point, > 0
    p50: float        # price at which demand is half of q_max

    def __post_init__(self):
        if not (self.q_max > 0 and self.k > 0 and self.p50 > 0):
            raise ValueError("q_max, k and p50 must be positive")

    def _s(self, p):
        return expit(-self.k * (np.asarray(p, dtype=float) - self.p50))

    def quantity(self, p):
        return self.q_max * self._s(p)

    def elasticity(self, p):
        p = np.asarray(p, dtype=float)
        # 1 - S(P) == expit(k (P - P50)): avoids the catastrophic cancellation of computing 1 - S
        return -self.k * expit(self.k * (p - self.p50)) * p

    def revenue(self, p):
        return np.asarray(p, dtype=float) * self.quantity(p)

    def revenue_maximizing_price(self) -> float:
        """Price where e(P) = -1 (marginal revenue zero): P (1 - S(P)) k = 1."""
        g = lambda p: 1.0 + float(self.elasticity(p))  # noqa: E731
        hi = max(2.0 / self.k, 2.0 * self.p50)
        for _ in range(60):
            if g(hi) < 0:
                break
            hi *= 2
        return brentq(g, 1e-12, hi, xtol=1e-12)


@dataclass(frozen=True)
class ElasticityFit:
    eps: float
    se_eps: float
    r2: float
    n: int
    intercept: float  # ln Q = intercept - eps ln P

    def model(self, prices) -> ConstantElasticityDemand:
        p0 = float(np.exp(np.mean(np.log(np.asarray(prices, dtype=float)))))
        return ConstantElasticityDemand(float(np.exp(self.intercept - self.eps * np.log(p0))), p0, self.eps)


def fit_constant_elasticity(prices, quantities) -> ElasticityFit:
    """Log-log OLS: ln Q = a - eps ln P. Returns eps with its standard error and R^2."""
    P, Q = np.asarray(prices, dtype=float), np.asarray(quantities, dtype=float)
    if P.shape != Q.shape or P.ndim != 1 or len(P) < 3:
        raise ValueError("need equal-length 1-D price and quantity arrays with at least 3 points")
    if not (np.isfinite(P).all() and np.isfinite(Q).all() and (P > 0).all() and (Q > 0).all()):
        raise ValueError("prices and quantities must be finite and positive")
    x, y = np.log(P), np.log(Q)
    sxx = float(np.sum((x - x.mean()) ** 2))
    if sxx == 0.0:
        raise ValueError("prices have no variation; elasticity is not identified")
    b = float(np.sum((x - x.mean()) * (y - y.mean())) / sxx)
    a = float(y.mean() - b * x.mean())
    resid = y - (a + b * x)
    sse = float(np.sum(resid**2))
    sst = float(np.sum((y - y.mean()) ** 2))
    se = float(np.sqrt(sse / (len(P) - 2) / sxx))
    return ElasticityFit(eps=-b, se_eps=se, r2=1.0 - sse / sst if sst > 0 else 1.0, n=len(P), intercept=a)


@dataclass(frozen=True)
class ShockResult:
    y0: float
    y1: float
    clean0: float
    clean1: float
    pct_price: float                  # exact repricing
    pct_price_duration_approx: float  # -D_mod (P_dirty/P_clean) dy  (+ convexity term)
    q0: float
    q1: float
    pct_demand: float                 # exact: from demand curve at the repriced clean price
    pct_demand_first_order: float     # e(P0) * duration-approx price change
    price_elasticity_point: float     # e(P0)
    price_elasticity_arc: float       # midpoint (arc) elasticity over the shock
    yield_elasticity_point: float     # e_y at y0
    modified_duration: float
    convexity: float


def yield_shock_demand(bond, settlement: date, y0: float, dy: float, demand) -> ShockResult:
    """Yield shock -> exact repricing -> demand response, with the duration/convexity bridge."""
    y1 = y0 + dy
    c0, c1 = clean_price_float(bond, settlement, y0), clean_price_float(bond, settlement, y1)
    if not (c0 > 0 and c1 > 0):
        raise ValueError("clean price must stay positive for a demand response")
    r = risk_measures(bond, settlement, y0)
    carry = r.dirty / c0                                     # P_dirty / P_clean
    pct_p_approx = -r.modified * carry * dy + 0.5 * r.convexity * carry * dy**2
    q0, q1 = float(demand.quantity(c0)), float(demand.quantity(c1))
    e0 = float(demand.elasticity(c0))
    pct_p = c1 / c0 - 1.0
    arc = ((q1 - q0) / ((q0 + q1) / 2)) / ((c1 - c0) / ((c0 + c1) / 2)) if c1 != c0 else e0
    return ShockResult(
        y0=y0, y1=y1, clean0=c0, clean1=c1, pct_price=pct_p, pct_price_duration_approx=pct_p_approx,
        q0=q0, q1=q1, pct_demand=q1 / q0 - 1.0, pct_demand_first_order=e0 * pct_p_approx,
        price_elasticity_point=e0, price_elasticity_arc=float(arc),
        yield_elasticity_point=(-e0 * r.modified * carry * y0) if y0 != 0 else float("nan"),
        modified_duration=r.modified, convexity=r.convexity)


def demand_response_batch(pf, y: np.ndarray, dy: float, eps) -> dict[str, np.ndarray]:
    """Vectorised constant-elasticity response for a whole portfolio: relative demand change
    Q1/Q0 - 1 = (P1/P0)^(-eps) - 1 from exact batch repricing. NaN where a price is not positive."""
    from ..batch import clean_price, risk
    y = np.asarray(y, dtype=float)
    p0, p1 = clean_price(pf, y), clean_price(pf, y + dy)
    r = risk(pf, y)
    eps = np.broadcast_to(np.asarray(eps, dtype=float), p0.shape)
    ok = (p0 > 0) & (p1 > 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = np.where(ok, p1 / np.where(ok, p0, 1.0), np.nan)
        pct_d = ratio ** (-eps) - 1.0
        eps_y = eps * r.modified * (r.dirty / np.where(ok, p0, np.nan)) * y
    return {"pct_price": ratio - 1.0, "pct_demand": pct_d, "yield_elasticity": eps_y}
