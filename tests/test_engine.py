"""The rules, one by one."""

from dataclasses import replace
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.shutter_planner.engine import (
    Conditions,
    Decision,
    Reason,
    Room,
    Season,
    Settings,
    Shutter,
    decide,
    ends_ajar,
    is_set_ajar,
    left_alone_until,
    morning_until,
    season_of,
    starts_day,
)

PARIS = ZoneInfo("Europe/Paris")
HOUSE = Settings()
EAST = Shutter(azimuth=90, heat_position=30)
BEDROOM = Shutter(azimuth=90, room=Room.BEDROOM, upper_floor=True, heat_position=10)


def at(hour: int, minute: int = 0, **kwargs) -> Conditions:
    """A July day, the sun in the east and high enough, unless told otherwise."""
    values = {"elevation": 30.0, "azimuth": 90.0, "season": Season.SUMMER, "tmax": 25.0}
    return Conditions(now=datetime(2026, 7, 15, hour, minute, tzinfo=PARIS), **(values | kwargs))


def result(shutter: Shutter, cond: Conditions, settings: Settings = HOUSE):
    decision = decide(shutter, cond, settings)
    return decision.position, decision.reason


def test_season_follows_the_forecast() -> None:
    assert season_of(24, HOUSE) is Season.SUMMER
    assert season_of(16, HOUSE) is Season.MID
    assert season_of(15.9, HOUSE) is Season.WINTER


def test_living_room_waits_for_its_time_and_for_the_dawn() -> None:
    assert result(EAST, at(7, 29)) == (0, Reason.NIGHT)
    assert result(EAST, at(7, 30)) == (100, Reason.DAY)
    # A winter morning: the time has come, the light has not.
    assert result(EAST, at(7, 45, elevation=-6)) == (0, Reason.NIGHT)


def test_bedroom_opens_at_its_own_time() -> None:
    assert result(BEDROOM, at(8, 59)) == (0, Reason.NIGHT)
    assert result(BEDROOM, at(9)) == (100, Reason.DAY)


def test_opened_by_hand_early_the_day_rules_apply_at_once() -> None:
    noon = datetime(2026, 7, 15, 12, tzinfo=PARIS)
    early = at(8, day_advanced_until=noon)
    assert result(BEDROOM, early) == (100, Reason.DAY)
    assert result(BEDROOM, replace(early, bright=True, indoor=24)) == (10, Reason.HEAT)


def test_lock_leaves_the_shutter_alone_until_its_end() -> None:
    cond = at(14, locked_until=datetime(2026, 7, 15, 15, tzinfo=PARIS))
    assert result(EAST, cond) == (None, Reason.LOCKED)
    assert result(EAST, replace(cond, now=cond.now + timedelta(hours=1))) == (100, Reason.DAY)


def test_evening() -> None:
    late = replace(EAST, late_evening=True)
    cat = replace(late, evening_position=30)
    assert result(EAST, at(21, elevation=-1)) == (0, Reason.NIGHT)
    assert result(late, at(21, elevation=-1)) == (100, Reason.DAY)
    assert result(cat, at(21, elevation=-4)) == (30, Reason.EVENING)
    assert result(cat, at(21, elevation=-4, away=True)) == (0, Reason.NIGHT)
    assert result(cat, at(23, elevation=-10)) == (0, Reason.NIGHT)


def test_heat_needs_the_sun_on_the_window_and_a_hot_room() -> None:
    hot = at(10, bright=True, indoor=23.5)
    assert result(EAST, hot) == (30, Reason.HEAT)
    assert result(EAST, replace(hot, indoor=23.4)) == (100, Reason.DAY)
    assert result(EAST, replace(hot, bright=False)) == (100, Reason.DAY)
    assert result(EAST, replace(hot, azimuth=200)) == (100, Reason.DAY)
    assert result(EAST, replace(hot, elevation=8)) == (100, Reason.DAY)
    assert result(replace(EAST, upper_floor=True), replace(hot, elevation=8)) == (30, Reason.HEAT)


def test_facade_to_the_north_wraps_around() -> None:
    north = Shutter(azimuth=0, heat_position=30)
    hot = at(10, bright=True, indoor=25)
    assert result(north, replace(hot, azimuth=300)) == (30, Reason.HEAT)
    assert result(north, replace(hot, azimuth=60)) == (30, Reason.HEAT)
    assert result(north, replace(hot, azimuth=180)) == (100, Reason.DAY)


def test_a_hot_forecast_is_enough_in_summer_only() -> None:
    cond = at(10, bright=True, tmax=27)
    assert result(EAST, cond) == (30, Reason.HEAT)
    assert result(EAST, replace(cond, season=Season.MID)) == (100, Reason.DAY)


def test_once_shaded_it_holds_through_clouds_and_one_degree() -> None:
    shaded = at(10, shading=True, indoor=22.5)
    assert result(EAST, shaded) == (30, Reason.HEAT)
    assert result(EAST, replace(shaded, indoor=22.4)) == (100, Reason.DAY)


def test_in_winter_only_a_room_really_too_hot_is_shaded() -> None:
    cond = at(10, season=Season.WINTER, bright=True, indoor=23.9, tmax=10)
    assert result(EAST, cond) == (100, Reason.DAY)
    assert result(EAST, replace(cond, indoor=24)) == (30, Reason.HEAT)


def test_sunshade_and_awning_keep_the_window_open() -> None:
    hot = at(10, bright=True, indoor=26)
    assert result(replace(EAST, heat_position=None), hot) == (100, Reason.DAY)
    assert result(EAST, replace(hot, keep_open=True)) == (100, Reason.KEPT_OPEN)


def test_summer_shade_holds_all_day() -> None:
    larder = replace(EAST, heat_position=10, summer_shade=True)
    assert result(larder, at(17, azimuth=260)) == (10, Reason.SUMMER_SHADE)
    assert result(larder, at(17, azimuth=260, season=Season.MID)) == (100, Reason.DAY)


@pytest.mark.parametrize(
    ("season", "azimuth", "bright", "expected"),
    [
        (Season.SUMMER, 90, False, (30, Reason.AWAY_SUN)),
        (Season.SUMMER, 250, True, (100, Reason.DAY)),
        (Season.WINTER, 90, True, (100, Reason.AWAY_SOLAR_GAIN)),
        (Season.WINTER, 90, False, (0, Reason.AWAY_INSULATION)),
        (Season.WINTER, 250, True, (0, Reason.AWAY_INSULATION)),
        (Season.MID, 90, False, (100, Reason.DAY)),
    ],
)
def test_away(season, azimuth, bright, expected) -> None:
    cond = at(10, season=season, azimuth=azimuth, bright=bright, away=True)
    assert result(EAST, cond) == expected


def test_settings_are_followed() -> None:
    house = Settings(morning=time(6), night=time(22), cooling_setpoint=20)
    assert result(EAST, at(6), house) == (100, Reason.DAY)
    assert result(EAST, at(22), house) == (0, Reason.NIGHT)
    assert result(EAST, at(10, bright=True, indoor=19.5), house) == (30, Reason.HEAT)


def july(hour: int, minute: int = 0, day: int = 15) -> datetime:
    return datetime(2026, 7, day, hour, minute, tzinfo=PARIS)


@pytest.mark.parametrize(
    ("shutter", "position", "now", "until"),
    [
        # In the day: the pause.
        (EAST, 50, july(10), july(12)),
        # A bedroom closed in the day: someone rests, a longer pause.
        (BEDROOM, 0, july(15), july(19)),
        (BEDROOM, 2, july(15), july(19)),
        # The night at the latest.
        (BEDROOM, 0, july(21), july(23)),
        (BEDROOM, 30, july(15), july(17)),
        # Before its opening: until it.
        (EAST, 100, july(6), july(7, 30)),
        (BEDROOM, 100, july(8), july(9)),
        # After everything closes: until the next opening.
        (EAST, 100, july(23, 30), july(7, 30, day=16)),
        (BEDROOM, 100, july(23, 30), july(9, day=16)),
    ],
)
def test_left_alone(shutter: Shutter, position: int, now: datetime, until: datetime) -> None:
    assert left_alone_until(shutter, position, now, HOUSE) == until


def test_left_alone_for_the_pause_chosen() -> None:
    house = replace(HOUSE, manual_pause=timedelta(minutes=30))
    assert left_alone_until(EAST, 50, july(10), house) == july(10, 30)


def test_a_closed_bedroom_is_left_for_its_own_pause() -> None:
    house = replace(HOUSE, bedroom_pause=timedelta(minutes=90))
    assert left_alone_until(BEDROOM, 0, july(10), house) == july(11, 30)
    assert left_alone_until(BEDROOM, 50, july(10), house) == july(12)


def test_opened_in_the_morning_its_day_begins() -> None:
    night, day = Decision(0, Reason.NIGHT), Decision(100, Reason.DAY)
    assert starts_day(night, 100, july(8))
    assert morning_until(july(8)) == july(12)
    # Only from the night, only opened, only in the morning.
    assert not starts_day(day, 100, july(8))
    assert not starts_day(night, 5, july(8))
    assert not starts_day(night, 100, july(12))
    assert not starts_day(None, 100, july(8))


def test_set_ajar_before_its_day() -> None:
    night, ajar = Decision(0, Reason.NIGHT), Decision(None, Reason.AJAR)
    day = Decision(100, Reason.DAY)
    assert is_set_ajar(night, 30, july(7))
    assert not starts_day(night, 30, july(7))
    # Moved again while ajar: still ajar, its day, or its night.
    assert is_set_ajar(ajar, 50, july(7))
    assert starts_day(ajar, 95, july(7))
    assert ends_ajar(ajar, 0)
    # Only before its day, only in the morning.
    assert not is_set_ajar(day, 30, july(8))
    assert not is_set_ajar(night, 30, july(23, 30))
    assert not is_set_ajar(None, 30, july(7))
    assert not ends_ajar(night, 0)


def test_ajar_until_its_day_begins() -> None:
    until = july(12)
    assert result(EAST, at(7, ajar_until=until)) == (None, Reason.AJAR)
    # Past the hour but before dawn, still ajar.
    assert result(EAST, at(8, elevation=-10, ajar_until=until)) == (None, Reason.AJAR)
    assert result(EAST, at(8, ajar_until=until)) == (100, Reason.DAY)
