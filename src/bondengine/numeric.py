"""Exact <-> Decimal helpers for the reference (audit) path."""
from __future__ import annotations

from decimal import Decimal, localcontext
from fractions import Fraction
from functools import wraps

PREC = 50


def to_decimal(x) -> Decimal:
    """Coerce int/str/float/Decimal to Decimal without binary-float noise (floats go via repr)."""
    if isinstance(x, Decimal):
        return x
    if isinstance(x, float):
        # float() first: np.float64 subclasses float but its repr is 'np.float64(0.1)' on NumPy 2
        return Decimal(repr(float(x)))
    return Decimal(x)


def frac_to_decimal(f: Fraction) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = PREC
        return Decimal(f.numerator) / Decimal(f.denominator)


def exact_precision(fn):
    """Run ``fn`` under a PREC-digit Decimal context so every exact-path operation
    (not just the ones we remembered to wrap) uses the same precision."""
    @wraps(fn)
    def wrapper(*a, **kw):
        with localcontext(prec=PREC):
            return fn(*a, **kw)
    return wrapper
