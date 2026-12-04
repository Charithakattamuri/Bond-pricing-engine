"""Price from yield. Two paths:

* ``*_exact``  : Decimal (50 digits) over exact Fraction timings -- the audit/reference path.
* ``*_float``  : float64 NumPy -- the fast path; the batch engine reuses the same maths.

Yield is an effective annual-style rate compounded ``m`` times per year: DF = (1 + y/m)^(-m * tau).
Default m = coupon frequency (market standard: price(y = coupon) = par on a coupon date);
zero-coupon bonds default to m = 1.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, localcontext

import numpy as np

from ..instruments import Bond
from ..numeric import PREC, exact_precision, frac_to_decimal, to_decimal
from .timeline import build_timeline


def default_compounding(bond: Bond) -> int:
    return bond.frequency if bond.frequency > 0 else 1


def _m(bond: Bond, compounding: int | None) -> int:
    m = default_compounding(bond) if compounding is None else compounding
    if m <= 0:
        raise ValueError("compounding must be positive")
    return m


def accrued_interest(bond: Bond, settlement: date) -> Decimal:
    """Accrued interest per 100 face."""
    return build_timeline(bond, settlement).accrued


# -------------------------- exact (Decimal) path ----------------------------
def dirty_price_exact(bond: Bond, settlement: date, ytm, compounding: int | None = None) -> Decimal:
    tl = build_timeline(bond, settlement)
    m = _m(bond, compounding)
    y = to_decimal(ytm)
    with localcontext() as ctx:
        ctx.prec = PREC
        base = 1 + y / m
        if base <= 0:
            raise ValueError("yield too negative: 1 + y/m must be positive")
        pv = Decimal(0)
        for tau, cf in zip(tl.tau, tl.cash):
            pv += cf * base ** (-(m * frac_to_decimal(tau)))
        return pv


@exact_precision
def clean_price_exact(bond: Bond, settlement: date, ytm, compounding: int | None = None) -> Decimal:
    return dirty_price_exact(bond, settlement, ytm, compounding) - accrued_interest(bond, settlement)


# ---------------------------- fast (float) path -----------------------------
def dirty_price_float(bond: Bond, settlement: date, ytm: float, compounding: int | None = None) -> float:
    tl = build_timeline(bond, settlement)
    m = _m(bond, compounding)
    base = 1.0 + ytm / m
    if base <= 0:
        raise ValueError("yield too negative: 1 + y/m must be positive")
    return float(np.dot(tl.cash_f, np.exp(-m * tl.tau_f * np.log(base))))


def clean_price_float(bond: Bond, settlement: date, ytm: float, compounding: int | None = None) -> float:
    return dirty_price_float(bond, settlement, ytm, compounding) - build_timeline(bond, settlement).accrued_f
