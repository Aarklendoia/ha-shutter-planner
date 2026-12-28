"""Where each shutter should be, and why. Plain Python: nothing of Home Assistant here."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from enum import StrEnum

OPEN = 100
CLOSED = 0

# The sun reaches a window when it is within this angle of the facade's axis.
FACING_ANGLE = 75
# Below this elevation the sun is taken to be masked; an upper floor sees it sooner.
FACING_ELEVATION = 10
FACING_ELEVATION_UPPER = 3
# Forecast maximum assumed until the forecast is known: no season, no shading.
DEFAULT_TMAX = 18.0
# Opened by hand before this hour, a shutter still at night starts its day instead.
NOON = time(12, 0)
# A bedroom closed by hand down to this is someone resting: left so until the night.
RESTING = 2
# Opened by hand beyond this, a shutter is no longer at night.
AJAR = 5
# Opened by hand at least this far, it is fully open; short of it, only ajar.
FULLY_OPEN = 95


class Season(StrEnum):
    WINTER = "winter"
    MID = "mid_season"
    SUMMER = "summer"


class Room(StrEnum):
    LIVING = "living"
    BEDROOM = "bedroom"


class Reason(StrEnum):
    """The rule that decided, the first that applies."""

    LOCKED = "locked"
    NIGHT = "night"
    AJAR = "ajar"
    EVENING = "evening"
    AWAY_SUN = "away_sun"
    AWAY_INSULATION = "away_insulation"
    AWAY_SOLAR_GAIN = "away_solar_gain"
    KEPT_OPEN = "kept_open"
    SUMMER_SHADE = "summer_shade"
    HEAT = "heat"
    DAY = "day"


# The rules that lower a shutter against the sun.
SHADING = frozenset({Reason.AWAY_SUN, Reason.SUMMER_SHADE, Reason.HEAT})


@dataclass(frozen=True)
class Settings:
    """What holds for the whole house."""

    morning: time = time(7, 30)
    bedroom_morning: time = time(9, 0)
    night: time = time(23, 0)
    dawn_elevation: float = -4.0
    dusk_elevation: float = 0.0
    late_dusk_elevation: float = -3.0
    cooling_setpoint: float = 24.0
    hot_day: float = 27.0
    summer_from: float = 24.0
    winter_below: float = 16.0
    # A shutter moved by hand in the day is left alone this long.
    manual_pause: timedelta = timedelta(hours=2)
    # A bedroom closed by hand in the day, someone resting: this long, the night at the latest.
    bedroom_pause: timedelta = timedelta(hours=4)


@dataclass(frozen=True)
class Shutter:
    """What is known of one shutter."""

    azimuth: float
    room: Room = Room.LIVING
    # Warms up sooner: lower thresholds, and the sun counts as soon as it is up.
    upper_floor: bool = False
    # Position against the heat; None: never lowered for it.
    heat_position: int | None = None
    # Stays open longer in the evening, for the light.
    late_evening: bool = False
    # Position from dusk to the night; 0: closed.
    evening_position: int = CLOSED
    # At the heat position all day in summer.
    summer_shade: bool = False


@dataclass(frozen=True)
class Conditions:
    """What is measured now, for one shutter."""

    now: datetime
    elevation: float
    azimuth: float
    season: Season = Season.MID
    tmax: float = DEFAULT_TMAX
    indoor: float | None = None
    # The sun really shines on the facade.
    bright: bool = False
    away: bool = False
    # Something asks for the window to stay clear, such as an awning already out.
    keep_open: bool = False
    # The previous decision lowered the shutter against the sun.
    shading: bool = False
    # Moved by hand: left alone until then.
    locked_until: datetime | None = None
    # Opened by hand before its time: its day has begun, until then.
    day_advanced_until: datetime | None = None
    # Set ajar by hand before its time: left so until its day begins, or until then.
    ajar_until: datetime | None = None


@dataclass(frozen=True)
class Decision:
    """A position, None to leave the shutter alone, and the rule behind it."""

    position: int | None
    reason: Reason


def season_of(tmax: float, settings: Settings) -> Season:
    """The season, from the day's forecast maximum."""
    if tmax >= settings.summer_from:
        return Season.SUMMER
    if tmax < settings.winter_below:
        return Season.WINTER
    return Season.MID


def is_facing(shutter: Shutter, azimuth: float, elevation: float) -> bool:
    """Whether the sun can reach the window."""
    gap = (azimuth - shutter.azimuth + 540) % 360 - 180
    floor = FACING_ELEVATION_UPPER if shutter.upper_floor else FACING_ELEVATION
    return abs(gap) < FACING_ANGLE and elevation > floor


def is_too_hot(shutter: Shutter, cond: Conditions, settings: Settings) -> bool:
    """Whether the room is too hot, or is going to be."""
    if cond.season is Season.WINTER:
        # The sun is welcome: only a room really too hot counts.
        return cond.indoor is not None and cond.indoor >= settings.cooling_setpoint
    # Once shaded, stay so until 1 °C lower, not to move back and forth.
    indoor_limit = (
        settings.cooling_setpoint - (1 if shutter.upper_floor else 0.5) - (1 if cond.shading else 0)
    )
    if cond.indoor is not None and cond.indoor >= indoor_limit:
        return True
    hot_day = settings.hot_day - (2 if shutter.upper_floor else 0)
    return cond.season is Season.SUMMER and cond.tmax >= hot_day


def decide(shutter: Shutter, cond: Conditions, settings: Settings) -> Decision:
    """The shutter's position: the first rule that applies wins."""
    now = cond.now
    clock = now.time()
    if cond.locked_until is not None and cond.locked_until > now:
        return Decision(None, Reason.LOCKED)

    afternoon = now.hour >= 12
    if shutter.room is Room.BEDROOM:
        day_begun = clock >= settings.bedroom_morning
    else:
        day_begun = clock >= settings.morning and (
            afternoon or cond.elevation >= settings.dawn_elevation
        )
    if cond.day_advanced_until is not None and cond.day_advanced_until > now:
        day_begun = True
    dusk = settings.late_dusk_elevation if shutter.late_evening else settings.dusk_elevation
    evening = afternoon and cond.elevation < dusk
    if clock >= settings.night:
        return Decision(CLOSED, Reason.NIGHT)
    if evening:
        if shutter.evening_position > CLOSED and not cond.away:
            return Decision(shutter.evening_position, Reason.EVENING)
        return Decision(CLOSED, Reason.NIGHT)
    if not day_begun:
        if cond.ajar_until is not None and cond.ajar_until > now:
            return Decision(None, Reason.AJAR)
        return Decision(CLOSED, Reason.NIGHT)

    facing = is_facing(shutter, cond.azimuth, cond.elevation)
    heat = shutter.heat_position
    if cond.away:
        if cond.season is Season.SUMMER and heat is not None and facing:
            return Decision(heat, Reason.AWAY_SUN)
        if cond.season is Season.WINTER:
            if facing and cond.bright:
                return Decision(OPEN, Reason.AWAY_SOLAR_GAIN)
            return Decision(CLOSED, Reason.AWAY_INSULATION)
    if heat is None:
        return Decision(OPEN, Reason.DAY)
    if cond.keep_open:
        return Decision(OPEN, Reason.KEPT_OPEN)
    if shutter.summer_shade and cond.season is Season.SUMMER:
        return Decision(heat, Reason.SUMMER_SHADE)
    # Once shaded, a passing cloud does not raise it.
    if facing and (cond.bright or cond.shading) and is_too_hot(shutter, cond, settings):
        return Decision(heat, Reason.HEAT)
    return Decision(OPEN, Reason.DAY)


def before_its_day(before: Decision | None, now: datetime) -> bool:
    """In the morning, while the shutter is still at night."""
    return now.time() < NOON and before is not None and before.reason in (Reason.NIGHT, Reason.AJAR)


def starts_day(before: Decision | None, position: int, now: datetime) -> bool:
    """Opened by hand in the morning while still at night: its day begins, rather than a pause."""
    return before_its_day(before, now) and position >= FULLY_OPEN


def is_set_ajar(before: Decision | None, position: int, now: datetime) -> bool:
    """Partly opened by hand while still at night: left so until its day begins."""
    return before_its_day(before, now) and AJAR < position < FULLY_OPEN


def ends_ajar(before: Decision | None, position: int) -> bool:
    """Closed again by hand after being ajar: back to its night."""
    return before is not None and before.reason is Reason.AJAR and position <= AJAR


def morning_until(now: datetime) -> datetime:
    """What is done by hand before the day holds until noon at the latest."""
    return datetime.combine(now.date(), NOON, now.tzinfo)


def left_alone_until(
    shutter: Shutter, position: int, now: datetime, settings: Settings
) -> datetime:
    """How long a shutter moved by hand is left as it is."""
    opening = settings.bedroom_morning if shutter.room is Room.BEDROOM else settings.morning
    night = datetime.combine(now.date(), settings.night, now.tzinfo)
    opens = datetime.combine(now.date(), opening, now.tzinfo)
    if now >= night:
        # Until the next opening.
        return opens + timedelta(days=1)
    if now < opens:
        return opens
    if shutter.room is Room.BEDROOM and position <= RESTING:
        return min(now + settings.bedroom_pause, night)
    return now + settings.manual_pause
