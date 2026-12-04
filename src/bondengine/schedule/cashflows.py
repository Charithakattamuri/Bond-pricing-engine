"""Coupon schedule generation.

Dates are generated *backward from maturity* (standard for bonds), always from the
maturity anchor rather than iteratively, so month-end drift is impossible. Accrual
dates are unadjusted; payment dates are business-day adjusted.

A period carries ``segments``: (start, end, ref_start, ref_end) tuples. A regular period has
one segment with itself as reference period; a short stub has one segment against a
*notional* regular period; a long stub has two quasi-period segments (ICMA Rule 251).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache

from ..conventions import DayCount, add_months, is_month_end, year_fraction
from ..instruments import Bond, StubRule
from ..numeric import exact_precision, frac_to_decimal

Segment = tuple[date, date, date, date]


@dataclass(frozen=True)
class Period:
    accrual_start: date
    accrual_end: date
    pay_date: date
    segments: tuple[Segment, ...]
    is_stub: bool

    def fraction_between(self, a: date, b: date, conv: DayCount, frequency: int) -> Fraction:
        """Year fraction of the part of this period lying in [a, b], clipped to the period.
        ICMA is evaluated per reference-period segment (stub-safe)."""
        a, b = max(a, self.accrual_start), min(b, self.accrual_end)
        if a >= b:
            return Fraction(0)
        if conv is DayCount.ACT_ACT_ICMA:
            total = Fraction(0)
            for s, e, rs, re in self.segments:
                lo, hi = max(a, s), min(b, e)
                if lo < hi:
                    total += year_fraction(lo, hi, conv, ref_start=rs, ref_end=re, frequency=frequency)
            return total
        return year_fraction(a, b, conv)

    def year_fraction(self, conv: DayCount, frequency: int) -> Fraction:
        return self.fraction_between(self.accrual_start, self.accrual_end, conv, frequency)


@dataclass(frozen=True)
class CashFlow:
    pay_date: date
    amount: Decimal       # per bond face (already scaled by face)
    kind: str             # "coupon" | "principal"
    period_index: int | None = None


@dataclass(frozen=True)
class Schedule:
    bond: Bond
    periods: tuple[Period, ...]
    redemption_date: date  # adjusted

    def _coupon_amount(self, period: Period) -> Decimal:
        """Unwrapped: callers must already be inside a PREC-digit context (hot-path use)."""
        b = self.bond
        yf = period.year_fraction(b.day_count, b.frequency)
        return b.face * b.coupon_rate * frac_to_decimal(yf)

    @exact_precision
    def coupon_amount(self, period: Period) -> Decimal:
        return self._coupon_amount(period)

    @exact_precision
    def cashflows(self) -> list[CashFlow]:
        b = self.bond
        out = [
            CashFlow(p.pay_date, self.coupon_amount(p), "coupon", i)
            for i, p in enumerate(self.periods)
        ]
        out.append(CashFlow(self.redemption_date, b.face * b.redemption / 100, "principal", None))
        return out

    @exact_precision
    def future_cashflows(self, settlement: date) -> list[CashFlow]:
        """Cash flows the buyer receives. A coupon whose accrual period ended on or before
        settlement belongs to the seller (so settling on a coupon date excludes that coupon)."""
        flows = []
        for i, p in enumerate(self.periods):
            if p.accrual_end > settlement:
                flows.append(CashFlow(p.pay_date, self.coupon_amount(p), "coupon", i))
        if self.bond.maturity_date > settlement:
            b = self.bond
            flows.append(CashFlow(self.redemption_date, b.face * b.redemption / 100, "principal", None))
        return flows

    def period_containing(self, d: date) -> Period | None:
        """Period with accrual_start <= d < accrual_end (None if d outside the bond's life)."""
        for p in self.periods:
            if p.accrual_start <= d < p.accrual_end:
                return p
        return None


def _regular_dates_backward(bond: Bond) -> tuple[list[date], date]:
    """Return (regular dates strictly after issue, ascending, ending at maturity) and the
    first regular date on/before issue ('prev_regular')."""
    step = bond.months_per_period
    eom = bond.eom and is_month_end(bond.maturity_date)
    dates = [bond.maturity_date]
    k = 1
    while True:
        d = add_months(bond.maturity_date, -step * k, eom)
        if d <= bond.issue_date:
            return dates[::-1], d
        dates.append(d)
        k += 1


@lru_cache(maxsize=4096)
def build_schedule(bond: Bond) -> Schedule:
    """Cached per (immutable, hashable) term sheet: the 10x-scale bottleneck mitigation."""
    adj = lambda d: bond.calendar.adjust(d, bond.bdc)  # noqa: E731
    redemption_date = adj(bond.maturity_date)
    if bond.is_zero_coupon:
        return Schedule(bond, (), redemption_date)

    regular, prev_regular = _regular_dates_backward(bond)
    step = bond.months_per_period
    has_stub = prev_regular < bond.issue_date

    boundaries = [bond.issue_date] + regular
    merge = has_stub and bond.stub is StubRule.LONG and len(regular) >= 2
    if merge:
        boundaries.pop(1)  # drop first regular date: stub + next period become one long period

    periods = []
    for i in range(len(boundaries) - 1):
        s, e = boundaries[i], boundaries[i + 1]
        if i == 0 and has_stub:
            r1 = regular[0]
            if merge:
                segs = ((s, r1, prev_regular, r1), (r1, e, r1, e))
            else:
                segs = ((s, e, prev_regular, e),)
            periods.append(Period(s, e, adj(e), segs, True))
        else:
            periods.append(Period(s, e, adj(e), ((s, e, s, e),), False))
    return Schedule(bond, tuple(periods), redemption_date)
