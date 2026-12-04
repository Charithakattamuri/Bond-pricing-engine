"""Deterministic synthetic bond universe (seeded) used by tests, benchmarks and `make run`."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from .conventions import BusinessDayConvention, Calendar, DayCount
from .instruments import Bond, StubRule


def random_universe(n: int, seed: int = 7, calendar: Calendar | None = None):
    """Return (bonds, settlements, yields) -- mixed conventions, stubs, EOM, 0.5-14% coupons."""
    rng = np.random.default_rng(seed)
    cal = calendar or Calendar.weekends_only()
    dcs = list(DayCount)
    bonds, sett, ys = [], [], []
    for _ in range(n):
        issue = date(2010, 1, 1) + timedelta(days=int(rng.integers(0, 5000)))
        mat = issue + timedelta(days=int(rng.integers(90, 365 * 25)))
        bonds.append(Bond(
            issue, mat, f"{rng.uniform(0.005, 0.14):.4f}", int(rng.choice([1, 2, 4, 12])),
            day_count=dcs[int(rng.integers(len(dcs)))], bdc=BusinessDayConvention.UNADJUSTED,
            calendar=cal, stub=StubRule.LONG if rng.random() < 0.3 else StubRule.SHORT,
            eom=bool(rng.random() < 0.5)))
        sett.append(issue + timedelta(days=int(rng.integers(0, (mat - issue).days))))
        ys.append(float(rng.uniform(-0.02, 0.35)))
    return bonds, sett, np.array(ys)
