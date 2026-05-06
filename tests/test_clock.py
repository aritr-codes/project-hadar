"""Clock is a pure function of tick. No state, no mutation, no surprise."""

from hadar.clock import (
    DAYS_PER_YEAR,
    HOURS_PER_DAY,
    Season,
    clock_at,
    is_day,
    season_of,
    ticks_per_day,
    ticks_per_year,
)
import pytest


def test_tick_zero_is_year_zero_day_zero_hour_zero():
    c = clock_at(0)
    assert c.year == 0
    assert c.day == 0
    assert c.hour == 0
    assert c.month == 0


def test_one_day_advance():
    c = clock_at(HOURS_PER_DAY)
    assert c.year == 0
    assert c.day == 1
    assert c.hour == 0


def test_one_year_advance():
    c = clock_at(HOURS_PER_DAY * DAYS_PER_YEAR)
    assert c.year == 1
    assert c.day == 0
    assert c.hour == 0


def test_mid_year_mid_day():
    # Year 2, day 100 (summer), hour 14.
    tick = 2 * HOURS_PER_DAY * DAYS_PER_YEAR + 100 * HOURS_PER_DAY + 14
    c = clock_at(tick)
    assert c.year == 2
    assert c.day == 100
    assert c.hour == 14
    assert c.season == Season.SUMMER


def test_season_boundaries():
    assert season_of(0) == Season.SPRING
    assert season_of(89) == Season.SPRING
    assert season_of(90) == Season.SUMMER
    assert season_of(179) == Season.SUMMER
    assert season_of(180) == Season.AUTUMN
    assert season_of(269) == Season.AUTUMN
    assert season_of(270) == Season.WINTER
    assert season_of(359) == Season.WINTER


def test_season_wraps():
    assert season_of(360) == Season.SPRING
    assert season_of(720) == Season.SPRING


def test_negative_tick_rejected():
    with pytest.raises(ValueError):
        clock_at(-1)


def test_day_night_split():
    # Hour 6..17 inclusive is day; 18..5 is night.
    assert not is_day(0)
    assert not is_day(5)
    assert is_day(6)
    assert is_day(12)
    assert is_day(17)
    assert not is_day(18)
    assert not is_day(23)


def test_constants_consistent():
    assert ticks_per_day() == HOURS_PER_DAY
    assert ticks_per_year() == HOURS_PER_DAY * DAYS_PER_YEAR


def test_month_advance():
    # Day 30 -> month 1.
    c = clock_at(30 * HOURS_PER_DAY)
    assert c.month == 1
    assert c.day_of_month == 0
    c = clock_at(45 * HOURS_PER_DAY)
    assert c.month == 1
    assert c.day_of_month == 15


def test_clock_is_deterministic():
    """Same tick -> same clock. Trivial but the locking property of D013."""
    for tick in [0, 1, 23, 24, 100, 9000, 8640, 100000]:
        a = clock_at(tick)
        b = clock_at(tick)
        assert a == b
