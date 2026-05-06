"""World clock: pure function of tick.

Per D013, no clock state is stored in the world. The mapping
    1 tick = 1 hour, 24 hours/day, 360 days/year, 12 months of 30 days
is fixed; querying time is `clock_at(world.tick)`.

If sim time scale ever needs to change, the constants here move; nothing else.
"""

from dataclasses import dataclass
from enum import Enum

HOURS_PER_DAY: int = 24
DAYS_PER_YEAR: int = 360
DAYS_PER_MONTH: int = 30
MONTHS_PER_YEAR: int = DAYS_PER_YEAR // DAYS_PER_MONTH


class Season(Enum):
    SPRING = "spring"
    SUMMER = "summer"
    AUTUMN = "autumn"
    WINTER = "winter"


@dataclass(frozen=True, slots=True)
class WorldClock:
    year: int
    day: int  # day of year, 0..359
    hour: int  # hour of day, 0..23
    month: int  # month of year, 0..11

    @property
    def day_of_month(self) -> int:
        return self.day % DAYS_PER_MONTH

    @property
    def season(self) -> Season:
        return season_of(self.day)


def clock_at(tick: int) -> WorldClock:
    if tick < 0:
        raise ValueError(f"tick must be non-negative, got {tick}")
    hour = tick % HOURS_PER_DAY
    total_days = tick // HOURS_PER_DAY
    day = total_days % DAYS_PER_YEAR
    year = total_days // DAYS_PER_YEAR
    month = day // DAYS_PER_MONTH
    return WorldClock(year=year, day=day, hour=hour, month=month)


def season_of(day_of_year: int) -> Season:
    """Spring 0..89, Summer 90..179, Autumn 180..269, Winter 270..359."""
    d = day_of_year % DAYS_PER_YEAR
    if d < 90:
        return Season.SPRING
    if d < 180:
        return Season.SUMMER
    if d < 270:
        return Season.AUTUMN
    return Season.WINTER


def is_day(tick: int) -> bool:
    """Daylight 6..18, night otherwise. Coarse; refine later if perception needs it."""
    h = tick % HOURS_PER_DAY
    return 6 <= h < 18


def ticks_per_day() -> int:
    return HOURS_PER_DAY


def ticks_per_year() -> int:
    return HOURS_PER_DAY * DAYS_PER_YEAR
