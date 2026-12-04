"""Absolute dates in the formats contracts use.

"March 1, 2027", "Mar. 1st, 2027", "1 March 2027", "the 1st day of March, 2027",
"the first day of March 2027", "03/01/2027" (US) or "01/03/2027" (EU), "2027-03-01".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .numbers import ORDINAL, parse_ordinal

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
    "oct": 10, "nov": 11, "dec": 12,
}
MONTH = r"(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"

DATE_RE = re.compile(
    rf"(?P<mdy>\b(?P<m1>{MONTH})\s+(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y1>\d{{4}})\b)"
    rf"|(?P<dmy>\b(?:the\s+)?(?P<d2>{ORDINAL}|\d{{1,2}})\s+(?:day\s+of\s+)?(?P<m2>{MONTH}),?\s+(?P<y2>\d{{4}})\b)"
    r"|(?P<iso>\b(?P<y3>\d{4})-(?P<m3>\d{2})-(?P<d3>\d{2})\b)"
    r"|(?P<num>\b(?P<a>\d{1,2})(?P<sep>[/-])(?P<b>\d{1,2})(?P=sep)(?P<y4>\d{4}|\d{2})\b)",
    re.I,
)
#: month and day without a year ("March 15"), for "annually on March 15"
MONTH_DAY = rf"(?:{MONTH})\s+\d{{1,2}}(?:st|nd|rd|th)?"


@dataclass
class DateMatch:
    start: int
    end: int
    text: str
    date: date
    issues: list[str] = field(default_factory=list)


def month_number(name: str) -> int:
    return MONTHS[name.lower().rstrip(".")]


def parse_month_day(text: str) -> tuple[int, int]:
    m = re.match(rf"({MONTH})\s+(\d{{1,2}})", text.strip(), re.I)
    if not m:
        raise ValueError(text)
    return month_number(m.group(1)), int(m.group(2))


def _build(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def find_dates(text: str, order: str = "US") -> list[DateMatch]:
    """Every absolute date in text. order='US' reads 03/01/2027 as March 1; 'EU' as 3 January."""
    out: list[DateMatch] = []
    for m in DATE_RE.finditer(text):
        issues: list[str] = []
        if m.group("mdy"):
            d = _build(int(m.group("y1")), month_number(m.group("m1")), int(m.group("d1")))
        elif m.group("dmy"):
            day = parse_ordinal(m.group("d2")) if not m.group("d2").isdigit() else int(m.group("d2"))
            d = _build(int(m.group("y2")), month_number(m.group("m2")), day) if day and day > 0 else None
        elif m.group("iso"):
            d = _build(int(m.group("y3")), int(m.group("m3")), int(m.group("d3")))
        else:
            a, b, y = int(m.group("a")), int(m.group("b")), m.group("y4")
            year = int(y) + 2000 if len(y) == 2 else int(y)
            month, day = (a, b) if order.upper() == "US" else (b, a)
            if month > 12 and day <= 12:
                month, day = day, month
                issues.append(f'"{m.group(0)}" cannot be {order.upper()} order; read it the other way round')
            elif a <= 12 and b <= 12 and a != b:
                issues.append(f'"{m.group(0)}" is ambiguous; read as {order.upper()} order (--date-order)')
            if len(y) == 2:
                issues.append(f'two-digit year "{y}" read as {year}')
            d = _build(year, month, day)
        if d is not None:
            out.append(DateMatch(m.start(), m.end(), m.group(0), d, issues))
    return out


def parse_date(text: str, order: str = "US") -> date:
    """Parse one date string; raises ValueError if none is found."""
    found = find_dates(text, order)
    if not found:
        raise ValueError(f"no date in {text!r}")
    return found[0].date
