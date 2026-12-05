"""Cash-flow timeline: the single source of truth for timing used by price, yield and risk.

Time convention ("street"/ISMA-style, matches Excel PRICE/YIELD for regular periods):
  w   = 1 - accrued_fraction / period_fraction  (portion of the current period remaining)
  n_p = 1 for a regular period, f * period_fraction for a stub (number of "regular periods" it spans)
  t_1 = w * n_p ;  t_j = t_1 + (j - 1)       (time to j-th future coupon, in periods)
  tau_j = t_j / f                            (years)

Using w = 1 - accrued/total (rather than days-to-next-coupon) keeps price continuous across
coupon dates and makes clean = dirty - accrued consistent even where 30/360 is non-additive.
Zero-coupon: tau = year_fraction(settlement, maturity) under the bond's day count.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache

import numpy as np

from ..conventions import DayCount, year_fraction
from ..instruments import Bond
from ..numeric import exact_precision, frac_to_decimal
from ..schedule import build_schedule


@dataclass(frozen=True)
class Timeline:
    settlement: date
    tau: tuple[Fraction, ...]          # exact years to each future cash flow
    cash: tuple[Decimal, ...]          # exact amounts per 100 face (coupons, final includes principal)
    accrued: Decimal                   # accrued interest per 100 face
    tau_f: np.ndarray = field(compare=False, repr=False)
    cash_f: np.ndarray = field(compare=False, repr=False)
    accrued_f: float = field(compare=False, repr=False, default=0.0)
    pay_t_f: np.ndarray = field(compare=False, repr=False, default=None)  # ACT/365F years to pay date


@lru_cache(maxsize=65536)
@exact_precision
def build_timeline(bond: Bond, settlement: date) -> Timeline:
    if not (bond.issue_date <= settlement < bond.maturity_date):
        raise ValueError(
            f"settlement {settlement} must satisfy issue {bond.issue_date} <= settlement < "
            f"maturity {bond.maturity_date}"
        )
    sched = build_schedule(bond)
    scale = Decimal(100) / bond.face

    if bond.is_zero_coupon:
        if bond.day_count is DayCount.ACT_ACT_ICMA:
            raise ValueError("ACT/ACT ICMA is undefined for zero-coupon bonds; use ACT/ACT ISDA")
        taus = [year_fraction(settlement, bond.maturity_date, bond.day_count)]
        cash = [bond.redemption]
        accrued = Decimal(0)
        pay_dates = [sched.redemption_date]
    else:
        f = bond.frequency
        cur = sched.period_containing(settlement)
        assert cur is not None
        total = cur.year_fraction(bond.day_count, f)
        accr_frac = cur.fraction_between(cur.accrual_start, settlement, bond.day_count, f)
        if total == 0:
            # Degenerate but legal: e.g. 30 Jan -> 31 Jan is 0 days under 30/360. No coupon accrues;
            # fall back to actual-day proportions for the remaining fraction instead of dividing by 0.
            w = Fraction((cur.accrual_end - settlement).days, (cur.accrual_end - cur.accrual_start).days)
        else:
            w = 1 - accr_frac / total
        n_p = Fraction(1) if not cur.is_stub else f * total
        t1 = w * n_p
        accrued = bond.coupon_rate * frac_to_decimal(accr_frac) * 100  # per 100 face
        taus, cash, pay_dates = [], [], []
        idx = sched.periods.index(cur)
        for j, p in enumerate(sched.periods[idx:]):
            taus.append((t1 + j) / f)
            cash.append(sched._coupon_amount(p) * scale)
            pay_dates.append(p.pay_date)
        cash[-1] += bond.redemption  # principal paid with last coupon; same tau
    tau_f = np.array([float(t) for t in taus])
    cash_f = np.array([float(c) for c in cash])
    # Curve discounting uses actual (business-day adjusted) payment dates, ACT/365F, floored at 0
    pay_t_f = np.array([max(0, (d - settlement).days) / 365.0 for d in pay_dates])
    return Timeline(settlement, tuple(taus), tuple(cash), accrued, tau_f, cash_f, float(accrued), pay_t_f)
