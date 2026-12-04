"""Date arithmetic with the conventions written down.

Rules chosen (see README, "How dates are computed"):

* "N days after X" is X + N calendar days: the day of X is not counted, the last day is.
  "N days before X" is X - N days.
* Months and years use an end-of-month clamp: Jan 31 + 1 month = Feb 28 (Feb 29 in a leap year).
  The day never spills into the next month. The same rule makes the anniversary of Feb 29 fall on
  Feb 28 in common years. leap_policy="roll" switches both to "spill into March 1" instead.
* "N business days after X" counts N days after X that are neither weekends nor holidays.
* A term of N years "commencing on S" ends on (S + N years) - 1 day.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta

from .holidays import BusinessCalendar


def last_day(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def add_months(d: date, n: int, leap_policy: str = "clamp") -> date:
    y, m = divmod(d.month - 1 + n, 12)
    year, month = d.year + y, m + 1
    end = last_day(year, month)
    if d.day <= end:
        return date(year, month, d.day)
    if leap_policy == "roll":
        return date(year, month, end) + timedelta(days=d.day - end)
    return date(year, month, end)


def add_years(d: date, n: int, leap_policy: str = "clamp") -> date:
    return add_months(d, 12 * n, leap_policy)


def add_business_days(d: date, n: int, cal: BusinessCalendar) -> tuple[date, list[date]]:
    """Move n business days from d (sign gives direction). Returns the date and the skipped holidays."""
    step = 1 if n >= 0 else -1
    remaining, cur, skipped = abs(n), d, []
    while remaining:
        cur += timedelta(days=step)
        if cal.is_business_day(cur):
            remaining -= 1
        elif cur.weekday() < 5:
            skipped.append(cur)
    return cur, skipped


def roll_forward(d: date, cal: BusinessCalendar) -> date:
    while not cal.is_business_day(d):
        d += timedelta(days=1)
    return d


def last_business_day(year: int, month: int, cal: BusinessCalendar) -> date:
    d = date(year, month, last_day(year, month))
    while not cal.is_business_day(d):
        d -= timedelta(days=1)
    return d


def shift(base: date, amount: int, unit: str, direction: int, cal: BusinessCalendar,
          leap_policy: str = "clamp") -> tuple[date, str]:
    """Apply an offset and return (result, one-line explanation)."""
    n = amount * direction
    sign = "+" if direction > 0 else "-"
    if unit == "business_day":
        out, skipped = add_business_days(base, n, cal)
        note = ""
        if skipped:
            names = ", ".join(f"{s.isoformat()} {cal.holiday_name(s)}" for s in skipped)
            note = f" (skipping weekends and {len(skipped)} holiday(s): {names})"
        return out, f"{base.isoformat()} {sign} {amount} business days = {out.isoformat()}{note}"
    if unit == "day":
        out = base + timedelta(days=n)
        return out, f"{base.isoformat()} {sign} {amount} calendar days = {out.isoformat()}"
    if unit == "week":
        out = base + timedelta(days=7 * n)
        return out, f"{base.isoformat()} {sign} {amount} weeks ({7 * amount} days) = {out.isoformat()}"
    months = n * (12 if unit == "year" else 1)
    out = add_months(base, months, leap_policy)
    clamp = ""
    if out.day != base.day:
        clamp = f" (day {base.day} does not exist in {out:%B %Y}; end-of-month rule gives {out.isoformat()})"
        if leap_policy == "roll":
            clamp = f" (day {base.day} does not exist in the target month; rolled forward to {out.isoformat()})"
    word = "years" if unit == "year" else "months"
    return out, f"{base.isoformat()} {sign} {amount} {word} = {out.isoformat()}{clamp}"
