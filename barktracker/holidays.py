"""Public holidays in Lower Saxony (Niedersachsen), worked out from the date of Easter, so there is
nothing to download or keep up to date. Used by the "Sundays and holidays" rule of the report."""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache


def easter(year: int) -> date:
    """Easter Sunday (the Gregorian calendar, Meeus/Jones/Butcher algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    el = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * el) // 451
    month = (h + el - 7 * m + 114) // 31
    day = (h + el - 7 * m + 114) % 31 + 1
    return date(year, month, day)


@lru_cache(maxsize=32)
def holidays(year: int) -> frozenset[date]:
    e = easter(year)
    return frozenset({
        date(year, 1, 1),                       # New Year's Day
        e - timedelta(days=2),                  # Good Friday
        e + timedelta(days=1),                  # Easter Monday
        date(year, 5, 1),                       # Labour Day
        e + timedelta(days=39),                 # Ascension Day
        e + timedelta(days=50),                 # Whit Monday
        date(year, 10, 3),                      # German Unity Day
        date(year, 10, 31),                     # Reformation Day (Lower Saxony since 2018)
        date(year, 12, 25), date(year, 12, 26),  # Christmas
    })


def is_rest_day(d: date) -> bool:
    """A Sunday or a public holiday."""
    return d.weekday() == 6 or d in holidays(d.year)
