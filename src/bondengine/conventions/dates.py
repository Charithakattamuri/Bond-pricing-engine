from __future__ import annotations

import calendar
from datetime import date


def last_day_of_month(y: int, m: int) -> int:
    return calendar.monthrange(y, m)[1]


def is_month_end(d: date) -> bool:
    return d.day == last_day_of_month(d.year, d.month)


def add_months(d: date, n: int, eom: bool = False) -> date:
    """Shift by ``n`` months. Day is clamped to month length; with ``eom`` the result is
    always the last day of the target month. Always computed from the anchor date
    (never iteratively) so repeated shifts cannot drift (31 Aug -> 28 Feb -> 28 Aug)."""
    total = d.year * 12 + (d.month - 1) + n
    y, m0 = divmod(total, 12)
    m = m0 + 1
    last = last_day_of_month(y, m)
    return date(y, m, last if eom else min(d.day, last))
