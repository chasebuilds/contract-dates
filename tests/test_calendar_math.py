from datetime import date

import pytest

from contract_dates.datemath import add_business_days, add_months, add_years, last_business_day, roll_forward, shift
from contract_dates.holidays import BusinessCalendar, nth_weekday, us_federal_holidays

CAL = BusinessCalendar()

# Published OPM federal holiday schedules (observed dates).
OPM_2022 = [date(2022, 1, 17), date(2022, 2, 21), date(2022, 5, 30), date(2022, 6, 20), date(2022, 7, 4),
            date(2022, 9, 5), date(2022, 10, 10), date(2022, 11, 11), date(2022, 11, 24), date(2022, 12, 26)]
OPM_2023 = [date(2023, 1, 2), date(2023, 1, 16), date(2023, 2, 20), date(2023, 5, 29), date(2023, 6, 19),
            date(2023, 7, 4), date(2023, 9, 4), date(2023, 10, 9), date(2023, 11, 10), date(2023, 11, 23),
            date(2023, 12, 25)]


def test_opm_2022_and_2023():
    assert list(us_federal_holidays(2022)) == OPM_2022
    assert list(us_federal_holidays(2023)) == OPM_2023


def test_new_years_on_saturday_is_observed_in_previous_year():
    h2021 = us_federal_holidays(2021)
    assert date(2021, 12, 31) in h2021 and "New Year" in h2021[date(2021, 12, 31)]
    assert date(2021, 12, 24) in h2021  # Christmas 2021 was a Saturday
    assert date(2021, 7, 5) in h2021  # July 4, 2021 was a Sunday


def test_shifts_2026_2027():
    assert date(2026, 7, 3) in us_federal_holidays(2026)
    h = us_federal_holidays(2027)
    for d in (date(2027, 6, 18), date(2027, 7, 5), date(2027, 12, 24), date(2027, 12, 31)):
        assert d in h
    assert date(2027, 11, 25) in h  # fourth Thursday


def test_juneteenth_starts_2021_and_unobserved_option():
    assert date(2020, 6, 19) not in us_federal_holidays(2020)
    assert date(2027, 6, 19) in us_federal_holidays(2027, observed_dates=False)


def test_nth_weekday():
    assert nth_weekday(2027, 5, 0, -1) == date(2027, 5, 31)
    assert nth_weekday(2027, 9, 0, 1) == date(2027, 9, 6)


def test_month_end_clamp_rule():
    assert add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)
    assert add_months(date(2027, 3, 31), 1) == date(2027, 4, 30)
    assert add_months(date(2027, 1, 31), 2) == date(2027, 3, 31)  # computed from the start, not chained
    assert add_months(date(2027, 11, 30), 3) == date(2028, 2, 29)
    assert add_months(date(2027, 5, 15), -6) == date(2026, 11, 15)


def test_roll_policy_spills_into_next_month():
    assert add_months(date(2027, 1, 31), 1, "roll") == date(2027, 3, 3)
    assert add_years(date(2028, 2, 29), 1, "roll") == date(2029, 3, 1)


def test_feb29_anniversaries():
    base = date(2028, 2, 29)
    assert [add_years(base, k) for k in range(1, 5)] == [date(2029, 2, 28), date(2030, 2, 28), date(2031, 2, 28),
                                                        date(2032, 2, 29)]


def test_business_days_across_thanksgiving_and_christmas():
    d, skipped = add_business_days(date(2027, 11, 24), 2, CAL)
    assert d == date(2027, 11, 29) and skipped == [date(2027, 11, 25)]
    d, skipped = add_business_days(date(2027, 12, 23), 1, CAL)
    assert d == date(2027, 12, 27) and skipped == [date(2027, 12, 24)]
    d, _ = add_business_days(date(2027, 12, 23), 5, CAL)
    assert d == date(2028, 1, 3)  # Dec 31, 2027 is the observed New Year's Day


def test_business_days_backwards_and_without_holidays():
    assert add_business_days(date(2027, 7, 6), -1, CAL)[0] == date(2027, 7, 2)
    assert add_business_days(date(2027, 7, 6), -1, BusinessCalendar("none"))[0] == date(2027, 7, 5)


def test_extra_holidays():
    cal = BusinessCalendar(extra=[date(2027, 3, 2)])
    assert add_business_days(date(2027, 3, 1), 1, cal)[0] == date(2027, 3, 3)


def test_last_business_day_and_roll_forward():
    assert last_business_day(2027, 12, CAL) == date(2027, 12, 30)
    assert last_business_day(2027, 7, CAL) == date(2027, 7, 30)
    assert roll_forward(date(2027, 7, 3), CAL) == date(2027, 7, 6)


def test_shift_explains_itself():
    out, line = shift(date(2027, 11, 24), 2, "business_day", 1, CAL)
    assert out == date(2027, 11, 29) and "Thanksgiving" in line
    out, line = shift(date(2027, 1, 31), 1, "month", 1, CAL)
    assert out == date(2027, 2, 28) and "end-of-month" in line
    out, line = shift(date(2027, 3, 31), 30, "day", -1, CAL)
    assert out == date(2027, 3, 1) and "- 30 calendar days" in line


def test_unknown_holiday_set():
    with pytest.raises(ValueError):
        BusinessCalendar("uk")
