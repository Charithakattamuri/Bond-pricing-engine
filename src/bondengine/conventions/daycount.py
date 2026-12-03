"""Day-count conventions.

All conventions return an *exact* ``fractions.Fraction`` so the Decimal/Fraction
reference path has zero rounding error. ``year_fraction_float`` is the fast-path
wrapper. Dates are plain ``datetime.date`` (no hidden timezone/library behaviour).

Definitions follow ISDA 2006 Definitions §4.16 and the SIA/NASD 30/360 rules
(the same as Excel DAYS360 basis 0 / YEARFRAC basis 0).
"""
from __future__ import annotations

import calendar
from datetime import date
from enum import Enum
from fractions import Fraction


class DayCount(str, Enum):
    THIRTY_360_US = "30/360 US"        # NASD / SIA, with Feb end-of-month rules
    THIRTY_360_BOND = "30/360 BOND"    # ISDA 2006 "30/360" (Bond Basis)
    THIRTY_E_360 = "30E/360"           # Eurobond basis (ICMA Rule 251.1(ii))
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    ACT_ACT_ISDA = "ACT/ACT ISDA"
    ACT_ACT_ICMA = "ACT/ACT ICMA"      # needs reference period + frequency


def _is_last_day_of_feb(d: date) -> bool:
    return d.month == 2 and d.day == calendar.monthrange(d.year, 2)[1]


def _is_leap(y: int) -> bool:
    return calendar.isleap(y)


def _thirty_360(d1: date, d2: date, conv: DayCount) -> int:
    y1, m1, dd1 = d1.year, d1.month, d1.day
    y2, m2, dd2 = d2.year, d2.month, d2.day
    if conv is DayCount.THIRTY_360_US:
        if _is_last_day_of_feb(d1) and _is_last_day_of_feb(d2):
            dd2 = 30
        if _is_last_day_of_feb(d1):
            dd1 = 30
        if dd2 == 31 and dd1 >= 30:
            dd2 = 30
        if dd1 == 31:
            dd1 = 30
    elif conv is DayCount.THIRTY_360_BOND:
        if dd1 == 31:
            dd1 = 30
        if dd2 == 31 and dd1 == 30:
            dd2 = 30
    elif conv is DayCount.THIRTY_E_360:
        dd1 = min(dd1, 30)
        dd2 = min(dd2, 30)
    else:  # pragma: no cover
        raise ValueError(conv)
    return 360 * (y2 - y1) + 30 * (m2 - m1) + (dd2 - dd1)


def day_count(d1: date, d2: date, conv: DayCount) -> int:
    """Numerator day count for ``conv`` (30/360 family gives synthetic days)."""
    if d2 < d1:
        raise ValueError(f"end {d2} precedes start {d1}")
    if conv in (DayCount.THIRTY_360_US, DayCount.THIRTY_360_BOND, DayCount.THIRTY_E_360):
        return _thirty_360(d1, d2, conv)
    return (d2 - d1).days


def year_fraction(
    d1: date,
    d2: date,
    conv: DayCount,
    *,
    ref_start: date | None = None,
    ref_end: date | None = None,
    frequency: int | None = None,
) -> Fraction:
    """Exact year fraction between ``d1`` and ``d2``.

    ``ref_start``/``ref_end``/``frequency`` are only used (and required) for
    ACT/ACT ICMA, where the fraction is relative to the regular coupon period
    containing the accrual interval.
    """
    if d2 < d1:
        raise ValueError(f"end {d2} precedes start {d1}")
    if d1 == d2:
        return Fraction(0)

    if conv in (DayCount.THIRTY_360_US, DayCount.THIRTY_360_BOND, DayCount.THIRTY_E_360):
        return Fraction(_thirty_360(d1, d2, conv), 360)
    if conv is DayCount.ACT_360:
        return Fraction((d2 - d1).days, 360)
    if conv is DayCount.ACT_365F:
        return Fraction((d2 - d1).days, 365)
    if conv is DayCount.ACT_ACT_ISDA:
        return _act_act_isda(d1, d2)
    if conv is DayCount.ACT_ACT_ICMA:
        if ref_start is None or ref_end is None or not frequency:
            raise ValueError("ACT/ACT ICMA requires ref_start, ref_end and frequency")
        period_days = (ref_end - ref_start).days
        if period_days <= 0:
            raise ValueError("reference period must have positive length")
        return Fraction((d2 - d1).days, frequency * period_days)
    raise ValueError(f"unsupported convention {conv}")  # pragma: no cover


def _act_act_isda(d1: date, d2: date) -> Fraction:
    y1, y2 = d1.year, d2.year
    len1 = 366 if _is_leap(y1) else 365
    if y1 == y2:
        return Fraction((d2 - d1).days, len1)
    len2 = 366 if _is_leap(y2) else 365
    days_in_y1 = (date(y1 + 1, 1, 1) - d1).days
    days_in_y2 = (d2 - date(y2, 1, 1)).days
    return Fraction(days_in_y1, len1) + (y2 - y1 - 1) + Fraction(days_in_y2, len2)


def year_fraction_float(d1: date, d2: date, conv: DayCount, **kw) -> float:
    return float(year_fraction(d1, d2, conv, **kw))
