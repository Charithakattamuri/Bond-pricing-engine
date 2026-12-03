from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum

from ..conventions import BusinessDayConvention, Calendar, DayCount
from ..numeric import to_decimal

VALID_FREQUENCIES = (0, 1, 2, 4, 12)  # 0 = zero coupon


class StubRule(str, Enum):
    SHORT = "Short"
    LONG = "Long"


@dataclass(frozen=True)
class Bond:
    """Fixed-rate bullet bond term sheet. Immutable, validated, hashable (so schedules
    can be cached per term sheet)."""

    issue_date: date
    maturity_date: date
    coupon_rate: Decimal            # annual, e.g. Decimal("0.0725")
    frequency: int = 2              # coupons per year; 0 = zero-coupon
    face: Decimal = Decimal(100)
    redemption: Decimal = Decimal(100)  # per 100 face (redemption premium/discount possible)
    day_count: DayCount = DayCount.THIRTY_360_US
    bdc: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    calendar: Calendar = field(default_factory=Calendar.india)
    stub: StubRule = StubRule.SHORT
    eom: bool = True                # month-end maturity rolls all coupon dates to month-end

    def __post_init__(self):
        object.__setattr__(self, "coupon_rate", to_decimal(self.coupon_rate))
        object.__setattr__(self, "face", to_decimal(self.face))
        object.__setattr__(self, "redemption", to_decimal(self.redemption))
        if self.maturity_date <= self.issue_date:
            raise ValueError("maturity must be after issue date")
        if self.frequency not in VALID_FREQUENCIES:
            raise ValueError(f"frequency must be one of {VALID_FREQUENCIES}")
        if self.face <= 0:
            raise ValueError("face must be positive")
        if self.redemption <= 0:
            raise ValueError("redemption must be positive")
        if self.coupon_rate < 0:
            raise ValueError("coupon_rate must be >= 0")
        if self.frequency == 0 and self.coupon_rate != 0:
            raise ValueError("zero-coupon bond (frequency=0) must have coupon_rate 0")
        if self.frequency > 0 and self.coupon_rate == 0:
            # legal (e.g. a 0% coupon bond with periodic schedule) but treat as zero-coupon
            object.__setattr__(self, "frequency", 0)

    @property
    def is_zero_coupon(self) -> bool:
        return self.frequency == 0

    @property
    def months_per_period(self) -> int:
        return 12 // self.frequency
