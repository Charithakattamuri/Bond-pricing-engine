"""Exact <-> Decimal helpers for the reference (audit) path."""
from __future__ import annotations

from decimal import Decimal, localcontext
from fractions import Fraction

PREC = 50


def to_decimal(x) -> Decimal:
    """Coerce int/str/float/Decimal to Decimal without binary-float noise (floats go via repr)."""
    if isinstance(x, Decimal):
        return x
    if isinstance(x, float):
        return Decimal(repr(x))
    return Decimal(x)


def frac_to_decimal(f: Fraction) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = PREC
        return Decimal(f.numerator) / Decimal(f.denominator)
