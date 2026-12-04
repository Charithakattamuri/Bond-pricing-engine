"""Analytic risk measures (no finite differences in production code; tests cross-check them).

With DF_j = (1 + y/m)^(-m tau_j) and PV = sum CF_j DF_j (dirty price P):
  Macaulay D  = sum tau_j CF_j DF_j / P
  Modified    = D / (1 + y/m)
  Convexity   = sum CF_j tau_j (tau_j + 1/m) (1 + y/m)^(-m tau_j - 2) / P
  DV01        = Modified * P * 1e-4      (price change per 1bp, per 100 face)
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np

from ..instruments import Bond
from .price import _m
from .timeline import build_timeline


@dataclass(frozen=True)
class Risk:
    dirty: float
    macaulay: float
    modified: float
    convexity: float
    dv01: float


def risk_measures(bond: Bond, settlement: date, ytm: float, compounding: int | None = None) -> Risk:
    tl = build_timeline(bond, settlement)
    m = _m(bond, compounding)
    base = 1.0 + ytm / m
    if base <= 0:
        raise ValueError("yield too negative: 1 + y/m must be positive")
    df = np.exp(-m * tl.tau_f * np.log(base))
    pv = tl.cash_f * df
    P = float(pv.sum())
    mac = float((tl.tau_f * pv).sum() / P)
    mod = mac / base
    conv = float((tl.cash_f * tl.tau_f * (tl.tau_f + 1.0 / m) * df / base**2).sum() / P)
    return Risk(P, mac, mod, conv, mod * P * 1e-4)
