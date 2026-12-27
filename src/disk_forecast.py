"""When a disk will be full. The checks of the server note its free space once a day (`mlsk watch`), and the growth of the last week goes on.

One big copy is no growth: the day with the most new data does not count. Without at least three days there is no answer, and neither when
the disk does not grow."""
from __future__ import annotations

import datetime
from typing import NamedTuple

DAYS = 7         # of growth that count
AT_LEAST = 3
SOON, NOT_SOON = 14, 21  # days until it is full: a warning, and the warning ends
DAY = 86400


class Forecast(NamedTuple):
    per_day: float   # bytes; not more than 0 when it does not grow
    days: float | None  # until it is full


def note(tracker: dict, now: float, free: int) -> None:
    """The first look of a day counts, so every day is measured at about the same time."""
    today, days = datetime.date.fromtimestamp(now).toordinal(), tracker.setdefault('days', [])
    if days and days[-1][0] > today:
        days.clear()  # the clock of the server was wrong
    if not days or days[-1][0] < today:
        days.append([today, int(free)])
        del days[:-(DAYS + 1)]


def look(tracker: dict, free: int) -> Forecast | None:
    days = tracker.get('days') or []
    grown = [((before - after) / (later - earlier), before - after, later - earlier) for (earlier, before), (later, after) in zip(days, days[1:])]
    if len(grown) < AT_LEAST:
        return None
    grown.remove(max(grown))
    per_day = sum(amount for _, amount, _ in grown) / sum(length for _, _, length in grown)
    return Forecast(per_day, free / per_day if per_day > 0 else None)


def soon(forecast: Forecast | None, already: bool) -> bool:
    """`already`: it was said before. It ends only when there is clearly more time again."""
    return bool(forecast and forecast.days is not None and forecast.days < (NOT_SOON if already else SOON))


def in_words(days: float) -> str:
    """`about 7 days`"""
    number = max(1, round(days))
    return f"about {number} day{'' if number == 1 else 's'}"


def size(amount: float) -> str:
    """`4 GiB`, `1.5 GiB` or `300 MiB`"""
    if amount >= 1024 ** 3:
        return f'{amount / 1024 ** 3:.1f}'.removesuffix('.0') + ' GiB'
    return f'{round(amount / 1024 ** 2)} MiB'
