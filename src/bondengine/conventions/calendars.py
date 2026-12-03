from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum


class BusinessDayConvention(str, Enum):
    UNADJUSTED = "Unadjusted"
    FOLLOWING = "Following"
    MODIFIED_FOLLOWING = "Modified Following"
    PRECEDING = "Preceding"


@dataclass(frozen=True)
class Calendar:
    """Weekend + holiday calendar.

    ``fixed_annual`` holds (month, day) holidays that recur every year. ``holidays``
    holds one-off dates (e.g. lunar/festival holidays, which no rule can generate: load
    them from the RBI/NSE list for the years you price). Nothing is hard-wired to a year.
    """

    name: str = "Weekends"
    weekend: frozenset[int] = frozenset({5, 6})  # Mon=0 ... Sun=6
    fixed_annual: frozenset[tuple[int, int]] = frozenset()
    holidays: frozenset[date] = field(default_factory=frozenset)

    @classmethod
    def weekends_only(cls) -> "Calendar":
        return cls()

    @classmethod
    def india(cls, extra_holidays: frozenset[date] = frozenset()) -> "Calendar":
        # National holidays with fixed Gregorian dates. Festival holidays vary by year
        # and must be passed in via ``extra_holidays``.
        return cls(
            name="India",
            fixed_annual=frozenset({(1, 26), (8, 15), (10, 2), (12, 25)}),
            holidays=frozenset(extra_holidays),
        )

    def is_business_day(self, d: date) -> bool:
        if d.weekday() in self.weekend:
            return False
        if (d.month, d.day) in self.fixed_annual or d in self.holidays:
            return False
        return True

    def _roll(self, d: date, step: int) -> date:
        while not self.is_business_day(d):
            d += timedelta(days=step)
        return d

    def adjust(self, d: date, conv: BusinessDayConvention) -> date:
        if conv is BusinessDayConvention.UNADJUSTED:
            return d
        if conv is BusinessDayConvention.FOLLOWING:
            return self._roll(d, 1)
        if conv is BusinessDayConvention.PRECEDING:
            return self._roll(d, -1)
        if conv is BusinessDayConvention.MODIFIED_FOLLOWING:
            f = self._roll(d, 1)
            return f if f.month == d.month else self._roll(d, -1)
        raise ValueError(conv)  # pragma: no cover
