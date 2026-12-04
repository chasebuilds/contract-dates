from datetime import date

import pytest

from contract_dates.dateparse import find_dates, parse_date, parse_month_day
from contract_dates.numbers import (
    int_to_ordinal_word,
    int_to_words,
    ordinal_suffix,
    parse_ordinal,
    parse_quantity,
    words_to_int,
)


@pytest.mark.parametrize("text,value", [
    ("thirty", 30), ("forty-five", 45), ("one hundred twenty", 120), ("one hundred and eighty", 180),
    ("ninety", 90), ("twelve", 12), ("two hundred seventy", 270), ("one thousand", 1000), ("zero", 0),
])
def test_words_to_int(text, value):
    assert words_to_int(text) == value


def test_words_to_int_rejects_non_numbers():
    assert words_to_int("thirty days") is None
    assert words_to_int("") is None


@pytest.mark.parametrize("text,value,conflict", [
    ("thirty (30)", 30, False), ("30", 30, False), ("thirty", 30, False), ("Ninety (90)", 90, False),
    ("one hundred twenty (120)", 120, False), ("thirty ( 30 )", 30, False),
    ("thirty (60)", 30, True), ("sixty (6)", 60, True),
])
def test_parse_quantity(text, value, conflict):
    q = parse_quantity(text)
    assert q.value == value
    assert q.conflict is conflict


def test_conflict_uses_words_and_says_so():
    q = parse_quantity("thirty (60)")
    assert (q.words, q.digits, q.value) == (30, 60, 30)
    assert "words say 30, figures say 60" in q.describe()


@pytest.mark.parametrize("text,value", [
    ("first", 1), ("1st", 1), ("fifteenth", 15), ("15th", 15), ("twenty-first", 21), ("thirty-first", 31),
    ("fifth (5th)", 5), ("last", -1), ("twentieth", 20), ("22nd", 22),
])
def test_parse_ordinal(text, value):
    assert parse_ordinal(text) == value


def test_word_round_trips():
    for n in range(0, 400):
        assert words_to_int(int_to_words(n)) == n
    for n in range(1, 32):
        assert parse_ordinal(int_to_ordinal_word(n)) == n
        assert parse_ordinal(ordinal_suffix(n)) == n


@pytest.mark.parametrize("text,expected", [
    ("March 1, 2027", date(2027, 3, 1)),
    ("Mar. 1, 2027", date(2027, 3, 1)),
    ("March 1st, 2027", date(2027, 3, 1)),
    ("Sept 30 2027", date(2027, 9, 30)),
    ("1 March 2027", date(2027, 3, 1)),
    ("the 1st day of March, 2027", date(2027, 3, 1)),
    ("the first day of March 2027", date(2027, 3, 1)),
    ("this twenty-first day of June, 2028", date(2028, 6, 21)),
    ("2027-03-01", date(2027, 3, 1)),
    ("03/01/2027", date(2027, 3, 1)),
    ("3-1-2027", date(2027, 3, 1)),
    ("February 29, 2028", date(2028, 2, 29)),
])
def test_absolute_formats_us(text, expected):
    assert parse_date(f"due on {text} at noon", "US") == expected


def test_eu_order():
    assert parse_date("03/01/2027", "EU") == date(2027, 1, 3)
    assert parse_date("25/12/2027", "EU") == date(2027, 12, 25)


def test_impossible_order_is_swapped_and_flagged():
    m = find_dates("on 25/12/2027", "US")[0]
    assert m.date == date(2027, 12, 25)
    assert "cannot be US order" in m.issues[0]


def test_ambiguous_numeric_is_flagged():
    m = find_dates("on 03/04/2027", "US")[0]
    assert m.date == date(2027, 3, 4)
    assert any("ambiguous" in i for i in m.issues)


def test_two_digit_year_and_invalid_dates():
    m = find_dates("by 3/1/27", "US")[0]
    assert m.date == date(2027, 3, 1) and "two-digit year" in m.issues[-1]
    assert find_dates("February 30, 2027") == []
    assert find_dates("February 29, 2027") == []


def test_section_numbers_are_not_dates():
    assert find_dates("see Section 12.3.10 and clause 4.1") == []


def test_spans_and_multiple_dates():
    text = "between January 5, 2027 and 2027-02-01"
    found = find_dates(text)
    assert [text[m.start:m.end] for m in found] == ["January 5, 2027", "2027-02-01"]


def test_month_day():
    assert parse_month_day("March 15") == (3, 15)
    assert parse_month_day("Feb. 29th") == (2, 29)
