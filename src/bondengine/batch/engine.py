"""Vectorized batch pricing engine.

Layout: CSR ("flat ragged array"). All cash flows of all rows live in one contiguous float64
array; ``offsets[i]:offsets[i+1]`` is row i's slice. Pricing is then a handful of NumPy
passes over the flat arrays plus one ``np.add.reduceat`` per reduction -- no Python loop over
bonds in the hot path.

Single source of truth: timelines come from ``pricing.timeline.build_timeline`` (the same
code the scalar/exact paths use), so batch-vs-scalar parity is structural, and is also
asserted by tests. Only the *summation* differs (reduceat vs np.dot), hence parity is
~1e-15 relative rather than bitwise vs the scalar path; the batch path is itself bitwise
deterministic and order-invariant (tested).

Failure isolation: a row whose settlement/term sheet is invalid is flagged ``valid=False``,
gets a finite placeholder flow so the math stays finite, and every output for it is NaN.
One bad bond can never poison a batch.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Sequence

import numpy as np

from ..instruments import Bond
from ..pricing.price import default_compounding
from ..pricing.timeline import Timeline, build_timeline


@dataclass(frozen=True)
class Portfolio:
    offsets: np.ndarray      # int64, shape (n+1,)
    tau: np.ndarray          # float64, shape (F,)  years to each cash flow
    cash: np.ndarray         # float64, shape (F,)  amount per 100 face
    accrued: np.ndarray      # float64, shape (n,)
    m: np.ndarray            # float64, shape (n,)  compounding frequency
    valid: np.ndarray        # bool,    shape (n,)
    errors: np.ndarray       # object,  shape (n,)  None or message
    pay_t: np.ndarray        # float64, shape (F,)  ACT/365F years from settlement to payment date

    @property
    def n(self) -> int:
        return len(self.accrued)

    @property
    def row_of_flow(self) -> np.ndarray:
        return np.repeat(np.arange(self.n), np.diff(self.offsets))

    def take(self, idx: np.ndarray) -> "Portfolio":
        """Gather rows (with repetition). Lets a universe of U distinct bonds be priced against
        Q >> U quotes without rebuilding any timeline."""
        idx = np.asarray(idx, dtype=np.int64)
        counts = np.diff(self.offsets)[idx]
        new_off = np.concatenate(([0], np.cumsum(counts))).astype(np.int64)
        row = np.repeat(np.arange(len(idx)), counts)
        src = self.offsets[:-1][idx][row] + (np.arange(new_off[-1]) - new_off[:-1][row])
        return Portfolio(new_off, self.tau[src], self.cash[src], self.accrued[idx], self.m[idx],
                         self.valid[idx], self.errors[idx], self.pay_t[src])


def build_portfolio(bonds: Sequence[Bond], settlements: date | Sequence[date],
                    compounding: int | None = None) -> Portfolio:
    n = len(bonds)
    if isinstance(settlements, date):
        settlements = [settlements] * n
    if len(settlements) != n:
        raise ValueError("bonds and settlements must have equal length")
    local: dict[tuple[Bond, date], Timeline | str] = {}  # Timeline, or error message
    errors = np.full(n, None, dtype=object)
    taus, cashes, pays = [], [], []
    counts = np.empty(n, dtype=np.int64)
    accrued, m, valid = np.zeros(n), np.empty(n), np.ones(n, dtype=bool)
    for i, (b, s) in enumerate(zip(bonds, settlements)):
        key = (b, s)
        if key not in local:
            try:
                local[key] = build_timeline(b, s)
            except ValueError as e:
                local[key] = str(e)
        tl = local[key]
        m[i] = default_compounding(b) if compounding is None else compounding
        if isinstance(tl, str):
            valid[i], errors[i] = False, tl
            taus.append(_PLACEHOLDER), cashes.append(_PLACEHOLDER), pays.append(_PLACEHOLDER)
            counts[i] = 1
        else:
            taus.append(tl.tau_f), cashes.append(tl.cash_f), pays.append(tl.pay_t_f)
            counts[i], accrued[i] = len(tl.tau_f), tl.accrued_f
    offsets = np.concatenate(([0], np.cumsum(counts))).astype(np.int64)
    tau = np.concatenate(taus) if n else np.empty(0)
    cash = np.concatenate(cashes) if n else np.empty(0)
    pay_t = np.concatenate(pays) if n else np.empty(0)
    return Portfolio(offsets, tau, cash, accrued, m, valid, errors, pay_t)


_PLACEHOLDER = np.array([1.0])  # finite stand-in flow for invalid rows (outputs are NaN)


# ------------------------------------------------------------------ kernels
def _discount(pf: Portfolio, y: np.ndarray):
    """Per-flow discount factors and the per-row base 1 + y/m. Rows with base <= 0 are
    out of domain: they get a safe base of 1 and are NaN'd by the caller."""
    y = np.asarray(y, dtype=np.float64)
    if y.shape != (pf.n,):
        raise ValueError(f"expected {pf.n} yields, got shape {y.shape}")
    base = 1.0 + y / pf.m
    ok = pf.valid & (base > 0) & np.isfinite(base)
    safe = np.where(ok, base, 1.0)
    row = pf.row_of_flow
    df = np.exp(-(pf.m * np.log(safe))[row] * pf.tau)
    return df, safe, ok, row


def _rowsum(pf: Portfolio, flows: np.ndarray) -> np.ndarray:
    if pf.n == 0:
        return np.empty(0)
    return np.add.reduceat(flows, pf.offsets[:-1])


def dirty_price(pf: Portfolio, y: np.ndarray) -> np.ndarray:
    df, _, ok, _ = _discount(pf, y)
    p = _rowsum(pf, pf.cash * df)
    return np.where(ok, p, np.nan)


def clean_price(pf: Portfolio, y: np.ndarray) -> np.ndarray:
    return dirty_price(pf, y) - pf.accrued


@dataclass(frozen=True)
class BatchRisk:
    dirty: np.ndarray
    macaulay: np.ndarray
    modified: np.ndarray
    convexity: np.ndarray
    dv01: np.ndarray


def risk(pf: Portfolio, y: np.ndarray) -> BatchRisk:
    df, base, ok, row = _discount(pf, y)
    pv = pf.cash * df
    P = _rowsum(pf, pv)
    mac = _rowsum(pf, pf.tau * pv) / P
    mod = mac / base
    m_f = pf.m[row]
    conv = _rowsum(pf, pf.cash * pf.tau * (pf.tau + 1.0 / m_f) * df) / (base**2 * P)
    nan = np.where(ok, 1.0, np.nan)
    return BatchRisk(P * nan, mac * nan, mod * nan, conv * nan, mod * P * 1e-4 * nan)


# ------------------------------------------------------------------ yield solver
def has_time(pf: Portfolio) -> np.ndarray:
    """False where every cash flow sits at time 0 under the day count (e.g. 30 vs 31 March in
    30/360): price is then independent of yield, so yield is not identified (duration is 0)."""
    if pf.n == 0:
        return np.empty(0, dtype=bool)
    return np.maximum.reduceat(pf.tau, pf.offsets[:-1]) > 0


def _price_and_slope(pf: Portfolio, y: np.ndarray):
    df, base, ok, row = _discount(pf, y)
    pv = pf.cash * df
    P = _rowsum(pf, pv)
    slope = -_rowsum(pf, pv * pf.tau) / base          # dP/dy  (< 0)
    return P, slope, ok


def solve_yield(pf: Portfolio, dirty: np.ndarray, tol: float = 1e-13, max_iter: int = 200) -> np.ndarray:
    """Vectorised bracketed Newton ("rtsafe"): Newton steps inside a maintained sign-change
    bracket, bisecting whenever a step leaves the bracket. Convergence is guaranteed because
    dirty price is strictly decreasing in y; Newton just makes it fast. (Brent is inherently
    scalar -- this is the batch analogue, parity-tested against it.)"""
    target = np.asarray(dirty, dtype=np.float64)
    if target.shape != (pf.n,):
        raise ValueError(f"expected {pf.n} prices, got shape {target.shape}")
    good = pf.valid & (target > 0) & np.isfinite(target) & has_time(pf)   # identified & usable
    tgt = np.where(good, target, 100.0)               # finite stand-in for bad rows

    def f(y):
        P, slope, ok = _price_and_slope(pf, y)
        return P - tgt, slope, ok

    edge = -pf.m + 1e-9
    lo = np.maximum(-0.5, edge)
    hi = np.ones(pf.n)
    for _ in range(80):                               # ensure f(lo) >= 0
        flo, _, _ = f(lo)
        need = flo < 0
        if not need.any():
            break
        lo = np.where(need, edge + (lo - edge) / 2, lo)
    for _ in range(80):                               # ensure f(hi) <= 0
        fhi, _, _ = f(hi)
        need = fhi > 0
        if not need.any():
            break
        hi = np.where(need, hi * 2, hi)
    flo, _, _ = f(lo)
    fhi, _, _ = f(hi)
    bracketed = (flo >= 0) & (fhi <= 0)

    out = 0.5 * (lo + hi)
    act = np.arange(pf.n)                             # rows still iterating
    sub, lo_a, hi_a, y_a, tgt_a = pf, lo, hi, out.copy(), tgt
    for _ in range(max_iter):
        P, slope, _ok = _price_and_slope(sub, y_a)
        fv = P - tgt_a
        lo_a = np.where(fv > 0, y_a, lo_a)            # price too high -> root is to the right
        hi_a = np.where(fv < 0, y_a, hi_a)
        with np.errstate(divide="ignore", invalid="ignore"):
            newton = y_a - fv / slope
        bad = ~np.isfinite(newton) | (newton <= lo_a) | (newton >= hi_a)
        y_new = np.where(bad, 0.5 * (lo_a + hi_a), newton)
        done = np.abs(y_new - y_a) <= tol * (1.0 + np.abs(y_new))
        out[act] = y_new
        y_a = y_new
        if done.all():
            break
        if done.sum() > 0.3 * len(act):               # active-set compaction: drop converged rows
            keep = ~done
            act, sub = act[keep], sub.take(np.flatnonzero(keep))
            lo_a, hi_a, y_a, tgt_a = lo_a[keep], hi_a[keep], y_a[keep], tgt_a[keep]
    return np.where(good & bracketed, out, np.nan)


def solve_yield_from_clean(pf: Portfolio, clean: np.ndarray) -> np.ndarray:
    return solve_yield(pf, np.asarray(clean, dtype=np.float64) + pf.accrued)


# ------------------------------------------------------------------ curve pricing
def dirty_price_curve(pf: Portfolio, curve, spread=0.0) -> np.ndarray:
    """Vectorised curve pricing. ``spread`` is a scalar or a per-row array (continuous z-spread)."""
    spread = np.broadcast_to(np.asarray(spread, dtype=np.float64), (pf.n,))
    row = pf.row_of_flow
    df = curve.discount_factor(pf.pay_t, spread[row])
    p = _rowsum(pf, pf.cash * df)
    return np.where(pf.valid, p, np.nan)


def clean_price_curve(pf: Portfolio, curve, spread=0.0) -> np.ndarray:
    return dirty_price_curve(pf, curve, spread) - pf.accrued
