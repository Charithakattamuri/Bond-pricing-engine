"""Zero-rate yield curve with spread support.

Rates are *continuously compounded zero rates* z(t); DF(t) = exp(-z(t) t); t in years (ACT/365F
from the bond's settlement date -- the curve is "as of" settlement). Two interpolators:

* ``loglinear_df``  : ln DF linear in t between nodes (piecewise-constant forwards), implicit node
                      (0, DF=1). Standard market choice; arbitrage-free while forwards stay >= 0.
* ``linear_zero``   : z(t) linear between nodes.

Beyond the last node and before the first, the zero rate is held flat (documented, not hidden).
A parallel z-spread s multiplies DF by exp(-s t).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

METHODS = ("loglinear_df", "linear_zero")


@dataclass(frozen=True)
class YieldCurve:
    tenors: tuple[float, ...]       # years, strictly increasing, > 0
    zero_rates: tuple[float, ...]   # continuously compounded
    method: str = "loglinear_df"

    def __post_init__(self):
        T = np.asarray(self.tenors, dtype=float)
        Z = np.asarray(self.zero_rates, dtype=float)
        if T.ndim != 1 or T.shape != Z.shape or len(T) == 0:
            raise ValueError("tenors and zero_rates must be equal-length, non-empty 1-D sequences")
        if not (np.isfinite(T).all() and np.isfinite(Z).all()):
            raise ValueError("tenors and zero_rates must be finite")
        if T[0] <= 0 or (np.diff(T) <= 0).any():
            raise ValueError("tenors must be strictly increasing and > 0")
        if self.method not in METHODS:
            raise ValueError(f"method must be one of {METHODS}")
        object.__setattr__(self, "tenors", tuple(float(x) for x in T))
        object.__setattr__(self, "zero_rates", tuple(float(x) for x in Z))

    def _ln_df(self, t: np.ndarray) -> np.ndarray:
        T, Z = np.asarray(self.tenors), np.asarray(self.zero_rates)
        if self.method == "linear_zero":
            return -np.interp(t, T, Z) * t                       # np.interp clamps => flat extrapolation
        knots_t = np.concatenate(([0.0], T))
        knots_l = np.concatenate(([0.0], -Z * T))
        inside = np.interp(t, knots_t, knots_l)
        return np.where(t > T[-1], -Z[-1] * t, inside)           # flat zero beyond last node

    def discount_factor(self, t, spread=0.0):
        t = np.asarray(t, dtype=float)
        if (t < 0).any() or not np.isfinite(t).all():
            raise ValueError("t must be finite and >= 0")
        return np.exp(self._ln_df(t) - np.asarray(spread, dtype=float) * t)

    def zero_rate(self, t):
        t = np.asarray(t, dtype=float)
        with np.errstate(divide="ignore", invalid="ignore"):
            z = np.where(t > 0, -self._ln_df(np.maximum(t, 1e-300)) / np.maximum(t, 1e-300), self.zero_rates[0])
        return z

    def forward_rate(self, t1: float, t2: float) -> float:
        """Continuously compounded forward rate between t1 < t2."""
        if not 0 <= t1 < t2:
            raise ValueError("need 0 <= t1 < t2")
        return float(-(self._ln_df(np.asarray(t2)) - self._ln_df(np.asarray(t1))) / (t2 - t1))

    def shifted(self, bp: float) -> "YieldCurve":
        return YieldCurve(self.tenors, tuple(z + bp * 1e-4 for z in self.zero_rates), self.method)
