"""Curve-based pricing: discount each cash flow on its actual (business-day adjusted) payment date.

dirty = sum_j CF_j * DF(t_j) * exp(-s t_j),  t_j = ACT/365F years from settlement to pay date.
Clean = dirty - accrued (same accrued as the yield path). Float64 only (interpolation uses exp/log).
"""
from __future__ import annotations

from datetime import date

import numpy as np
from scipy.optimize import brentq

from ..instruments import Bond
from ..market import YieldCurve
from .timeline import build_timeline


def dirty_price_curve(bond: Bond, settlement: date, curve: YieldCurve, spread: float = 0.0) -> float:
    tl = build_timeline(bond, settlement)
    return float(np.dot(tl.cash_f, curve.discount_factor(tl.pay_t_f, spread)))


def clean_price_curve(bond: Bond, settlement: date, curve: YieldCurve, spread: float = 0.0) -> float:
    return dirty_price_curve(bond, settlement, curve, spread) - build_timeline(bond, settlement).accrued_f


def z_spread(bond: Bond, settlement: date, curve: YieldCurve, dirty: float) -> float:
    """Parallel continuously-compounded spread s such that curve price(s) == dirty (Brent)."""
    if not dirty > 0:
        raise ValueError("price must be positive")
    f = lambda s: dirty_price_curve(bond, settlement, curve, s) - dirty  # noqa: E731
    lo, hi = -1.0, 1.0
    for _ in range(40):                 # price is strictly decreasing in s: widen until bracketed
        if f(lo) >= 0:
            break
        lo *= 2
    for _ in range(40):
        if f(hi) <= 0:
            break
        hi *= 2
    if f(lo) < 0 or f(hi) > 0:
        raise ValueError("could not bracket a z-spread for this price")
    return brentq(f, lo, hi, xtol=1e-14, rtol=4 * 2.220446049250313e-16, maxiter=300)
