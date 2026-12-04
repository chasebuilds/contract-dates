"""Number words, "thirty (30)" pairs, ordinals, and the conflict check between words and figures."""

from __future__ import annotations

import re
from dataclasses import dataclass

ONES = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
ORDINAL_ONES = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
    "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14,
    "fifteenth": 15, "sixteenth": 16, "seventeenth": 17, "eighteenth": 18, "nineteenth": 19,
}
ORDINAL_TENS = {"twentieth": 20, "thirtieth": 30, "fortieth": 40, "fiftieth": 50, "sixtieth": 60}

_CARD = "|".join(sorted([*ONES, *TENS], key=len, reverse=True))
_ORD = "|".join(sorted([*ORDINAL_ONES, *ORDINAL_TENS], key=len, reverse=True))
_TENS = "|".join(TENS)

#: cardinal number words, e.g. "thirty", "forty-five", "one hundred twenty"
NUM_WORDS = rf"\b(?:{_CARD})(?:(?:[\s-]+|\s+and\s+)(?:{_CARD}|hundred|thousand))*\b"
#: a quantity as written in contracts: "thirty (30)", "30", "thirty". Non-capturing; parse with parse_quantity.
QTY = rf"(?:{NUM_WORDS}\s*\(\s*\d{{1,4}}\s*\)|\b\d{{1,4}}\b|{NUM_WORDS})"
#: ordinal: "first", "twenty-first", "1st", "fifteenth (15th)", "last"
ORDINAL = (rf"(?:(?:(?:{_TENS})-)?(?:{_ORD})(?:\s*\(\s*\d{{1,2}}(?:st|nd|rd|th)\s*\))?"
           r"|\d{1,2}(?:st|nd|rd|th)|last)")


def words_to_int(text: str) -> int | None:
    """'one hundred twenty' -> 120. Returns None if any token is not a number word."""
    total = current = 0
    tokens = [t for t in re.split(r"[\s-]+", text.lower().strip()) if t and t != "and"]
    if not tokens:
        return None
    for tok in tokens:
        if tok in ONES:
            current += ONES[tok]
        elif tok in TENS:
            current += TENS[tok]
        elif tok == "hundred":
            current = (current or 1) * 100
        elif tok == "thousand":
            total += (current or 1) * 1000
            current = 0
        else:
            return None
    return total + current


@dataclass(frozen=True)
class Quantity:
    value: int
    words: int | None
    digits: int | None
    text: str

    @property
    def conflict(self) -> bool:
        return self.words is not None and self.digits is not None and self.words != self.digits

    def describe(self) -> str:
        if self.conflict:
            return (f'"{self.text}": words say {self.words}, figures say {self.digits}; '
                    f"using the words ({self.value}) and flagging for review")
        return f'"{self.text}" = {self.value}'


_PAIR = re.compile(rf"^\s*(?P<w>{NUM_WORDS})\s*\(\s*(?P<d>\d+)\s*\)\s*$", re.I)


def parse_quantity(text: str) -> Quantity | None:
    """Parse "thirty (30)", "30" or "thirty".

    When words and figures disagree ("thirty (60)") the words control, following the common
    drafting rule (UCC 3-114 for instruments), and the Quantity reports conflict=True.
    """
    t = text.strip()
    m = _PAIR.match(t)
    if m:
        w, d = words_to_int(m.group("w")), int(m.group("d"))
        return Quantity(w if w is not None else d, w, d, t)
    if t.isdigit():
        return Quantity(int(t), None, int(t), t)
    w = words_to_int(t)
    return Quantity(w, w, None, t) if w is not None else None


def parse_ordinal(text: str) -> int | None:
    """'first' -> 1, 'twenty-first' -> 21, '15th' -> 15, 'fifteenth (15th)' -> 15, 'last' -> -1."""
    t = text.lower().strip()
    if t == "last":
        return -1
    t = re.sub(r"\s*\(.*\)$", "", t)
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)", t)
    if m:
        return int(m.group(1))
    parts = t.split("-")
    if len(parts) == 2 and parts[0] in TENS and parts[1] in ORDINAL_ONES:
        return TENS[parts[0]] + ORDINAL_ONES[parts[1]]
    return ORDINAL_ONES.get(t) or ORDINAL_TENS.get(t)


_ONES_WORDS = {v: k for k, v in ONES.items()}
_TENS_WORDS = {v: k for k, v in TENS.items()}


def int_to_words(n: int) -> str:
    """120 -> 'one hundred twenty'. Used by the synthetic generator."""
    if n < 20:
        return _ONES_WORDS[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS_WORDS[tens * 10] + (f"-{_ONES_WORDS[ones]}" if ones else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return f"{_ONES_WORDS[hundreds]} hundred" + (f" {int_to_words(rest)}" if rest else "")
    raise ValueError("only 0-999 supported")


_ORD_WORDS = {v: k for k, v in ORDINAL_ONES.items()}


def int_to_ordinal_word(n: int) -> str:
    if n in _ORD_WORDS:
        return _ORD_WORDS[n]
    if n in ORDINAL_TENS.values():
        return next(k for k, v in ORDINAL_TENS.items() if v == n)
    tens, ones = divmod(n, 10)
    return f"{_TENS_WORDS[tens * 10]}-{_ORD_WORDS[ones]}"


def ordinal_suffix(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return str(n) + {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
