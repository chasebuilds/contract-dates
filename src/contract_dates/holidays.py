"""US federal holidays computed by rule (5 U.S.C. 6103), plus a business-day calendar.

Observed-date rule: a fixed-date holiday that falls on a Saturday is observed the Friday before,
and one that falls on a Sunday is observed the Monday after. New Year's Day on a Saturday is
therefore observed on December 31 of the previous year, which is why each year is computed
from its neighbours too. Inauguration Day (DC area only) is not included.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """n-th given weekday (Mon=0) of a month; n=-1 means the last one."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def observed(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def _actual(year: int) -> list[tuple[date, str, bool]]:
    """(date, name, is_fixed_date) for one calendar year."""
    out = [
        (date(year, 1, 1), "New Year's Day", True),
        (nth_weekday(year, 1, 0, 3), "Birthday of Martin Luther King, Jr.", False),
        (nth_weekday(year, 2, 0, 3), "Washington's Birthday", False),
        (nth_weekday(year, 5, 0, -1), "Memorial Day", False),
        (date(year, 7, 4), "Independence Day", True),
        (nth_weekday(year, 9, 0, 1), "Labor Day", False),
        (nth_weekday(year, 10, 0, 2), "Columbus Day", False),
        (date(year, 11, 11), "Veterans Day", True),
        (nth_weekday(year, 11, 3, 4), "Thanksgiving Day", False),
        (date(year, 12, 25), "Christmas Day", True),
    ]
    if year >= 2021:
        out.append((date(year, 6, 19), "Juneteenth National Independence Day", True))
    return out


def us_federal_holidays(year: int, observed_dates: bool = True) -> dict[date, str]:
    """Holidays whose (observed) date falls in `year`, mapped to their names."""
    result: dict[date, str] = {}
    for y in (year - 1, year, year + 1):
        for d, name, fixed in _actual(y):
            when = observed(d) if (observed_dates and fixed) else d
            if when.year == year:
                result[when] = name + (" (observed)" if when != d else "")
    return dict(sorted(result.items()))


class BusinessCalendar:
    """Weekends plus a holiday set. kind='us-federal' or 'none'; `extra` adds dates (company closures)."""

    def __init__(self, kind: str = "us-federal", extra: Iterable[date] = ()):
        if kind not in ("us-federal", "none"):
            raise ValueError(f"unknown holiday set: {kind}")
        self.kind = kind
        self.extra = frozenset(extra)
        self._cache: dict[int, dict[date, str]] = {}

    def holidays(self, year: int) -> dict[date, str]:
        if year not in self._cache:
            base = us_federal_holidays(year) if self.kind == "us-federal" else {}
            base.update({d: "Extra holiday" for d in self.extra if d.year == year})
            self._cache[year] = base
        return self._cache[year]

    def holiday_name(self, d: date) -> str | None:
        return self.holidays(d.year).get(d)

    def is_business_day(self, d: date) -> bool:
        return d.weekday() < 5 and d not in self.holidays(d.year)
