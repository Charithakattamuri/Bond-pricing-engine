"""Yield from price using Brent's method on a guaranteed bracket.

Why Brent, not Newton: dirty price is strictly decreasing and convex in y, but Newton can
overshoot into 1 + y/m <= 0 (undefined) for high-yield/short-dated bonds or bad seeds. Brent
with an expanding sign-change bracket never leaves the domain and always converges.
"""
from __future__ import annotations

from datetime import date

from scipy.optimize import brentq

from ..instruments import Bond
from .price import _m, dirty_price_float
from .timeline import build_timeline


def yield_from_dirty(bond: Bond, settlement: date, dirty: float, compounding: int | None = None,
                     xtol: float = 1e-14) -> float:
    if not dirty > 0:
        raise ValueError("price must be positive")
    m = _m(bond, compounding)
    lo_limit = -m + 1e-9                      # domain edge: 1 + y/m > 0
    f = lambda y: dirty_price_float(bond, settlement, y, m) - dirty  # noqa: E731
    lo, hi = max(-0.5, lo_limit), 1.0
    flo, fhi = f(lo), f(hi)
    for _ in range(80):                       # price(lo) < target: halve the distance to domain edge
        if flo >= 0:
            break
        lo = lo_limit + (lo - lo_limit) / 2
        flo = f(lo)
    for _ in range(80):                       # price(hi) > target: double the yield
        if fhi <= 0:
            break
        hi *= 2
        fhi = f(hi)
    if flo < 0 or fhi > 0:
        raise ValueError("could not bracket a yield for this price")
    return brentq(f, lo, hi, xtol=xtol, rtol=4 * 2.220446049250313e-16, maxiter=200)


def yield_from_clean(bond: Bond, settlement: date, clean: float, compounding: int | None = None) -> float:
    return yield_from_dirty(bond, settlement, clean + build_timeline(bond, settlement).accrued_f, compounding)
