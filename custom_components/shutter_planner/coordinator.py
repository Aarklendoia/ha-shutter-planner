"""Read the house, decide for every shutter, and drive them when asked to."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from functools import partial
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import (
    STATE_CLOSING,
    STATE_HOME,
    STATE_ON,
    STATE_OPEN,
    STATE_OPENING,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import const
from .engine import (
    DEFAULT_TMAX,
    Conditions,
    Decision,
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

_LOGGER = logging.getLogger(__name__)

SUN = "sun.sun"
FORECAST_INTERVAL = timedelta(minutes=30)
STORAGE_VERSION = 1
SAVE_DELAY = 10
# An awning is out beyond this position.
AWNING_OUT = 5

# Driving, as the package it replaces did.
# Every so often the decisions are applied again, in case a command was lost.
APPLY_INTERVAL = timedelta(minutes=10)
# Seconds to wait before applying: shutters moved by hand together are all seen first.
APPLY_DELAY = 3
# Seconds between two commands, for the radio.
COMMAND_GAP = 2
# A shutter this close to its position is there.
TOLERANCE = 3
# Further than this from the last position sent, a shutter was moved by someone else.
HAND_GAP = 5
# Seconds a position must hold before it counts as a move by hand.
SETTLE = 45
# A move this soon after a position was sent is that command's.
OWN_MOVE = timedelta(seconds=30)
# A shutter that moved this recently, away from its last position, may be in someone's hands.
RECENT_MOVE = timedelta(seconds=90)
# Said to be moving for longer than this, a shutter is not: the end of its move was lost.
STUCK = timedelta(minutes=3)
MOVING = (STATE_OPENING, STATE_CLOSING)
NOT_READY = (STATE_UNAVAILABLE, STATE_UNKNOWN)

type ShutterPlannerConfigEntry = ConfigEntry[ShutterPlannerCoordinator]


@dataclass(frozen=True)
class Plan:
    """The decisions, by shutter (id of its subentry), and what they rest on."""

    season: Season
    tmax: float | None
    decisions: dict[str, Decision] = field(default_factory=dict)


def settings_from(options: dict[str, Any]) -> Settings:
    """Settings from the options; anything missing keeps its default."""
    values: dict[str, Any] = {}
    for key in (const.CONF_MORNING, const.CONF_BEDROOM_MORNING, const.CONF_NIGHT):
        if options.get(key):
            values[key] = time.fromisoformat(options[key])
    for key in (
        const.CONF_DAWN_ELEVATION,
        const.CONF_DUSK_ELEVATION,
        const.CONF_LATE_DUSK_ELEVATION,
        const.CONF_COOLING_SETPOINT,
        const.CONF_HOT_DAY,
        const.CONF_SUMMER_FROM,
        const.CONF_WINTER_BELOW,
    ):
        if options.get(key) is not None:
            values[key] = float(options[key])
    for key in (const.CONF_MANUAL_PAUSE, const.CONF_BEDROOM_PAUSE):
        if options.get(key) is not None:
            values[key] = timedelta(minutes=float(options[key]))
    return Settings(**values)


def shutter_from(data: dict[str, Any], azimuth: float) -> Shutter:
    heat = data.get(const.CONF_HEAT_POSITION)
    return Shutter(
        azimuth=azimuth,
        room=Room(data[const.CONF_ROOM]),
        upper_floor=data.get(const.CONF_UPPER_FLOOR, False),
        heat_position=None if heat is None else int(heat),
        late_evening=data.get(const.CONF_LATE_EVENING, False),
        evening_position=int(data.get(const.CONF_EVENING_POSITION) or 0),
        summer_shade=data.get(const.CONF_SUMMER_SHADE, False),
    )


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _times(stored: dict[str, str] | None, known: set[str]) -> dict[str, datetime]:
    """Times kept in storage, for the shutters that still exist."""
    times = {}
    for id_, value in (stored or {}).items():
        if id_ in known and (moment := dt_util.parse_datetime(value)) is not None:
            times[id_] = moment
    return times


def is_away(state: State | None) -> bool:
    """Nobody home: an alarm fully armed, a person out, a switch turned on."""
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return False
    if state.domain == "alarm_control_panel":
        return state.state in ("armed_away", "armed_vacation")
    if state.domain == "person":
        return state.state != STATE_HOME
    return state.state == STATE_ON


def keeps_open(state: State | None) -> bool:
    """An awning out, or anything else on or open."""
    if state is None:
        return False
    position = _number(state.attributes.get("current_position"))
    if state.domain == "cover" and position is not None:
        return position > AWNING_OUT
    return state.state in (STATE_ON, STATE_OPEN)


class ShutterPlannerCoordinator(DataUpdateCoordinator[Plan]):
    """Decides again when an input changes, and every minute; drives the shutters if asked to."""

    config_entry: ShutterPlannerConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ShutterPlannerConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=const.DOMAIN)
        self.settings = settings_from(dict(entry.options))
        self.forced_season: Season | None = None
        self.driving = False
        # The last position sent to each shutter, or seen after a move by hand.
        self.targets: dict[str, int] = {}
        # Shutters left alone after a move by hand, until then (UTC).
        self.locks: dict[str, datetime] = {}
        # Shutters opened by hand in the morning: their day has begun, until then (UTC).
        self.days: dict[str, datetime] = {}
        # Shutters set ajar by hand before their day: left so until it begins, or then (UTC).
        self.ajar: dict[str, datetime] = {}
        self._options = entry.options
        self._facades = self._subentries(const.SUBENTRY_FACADE)
        self._shutters = self._subentries(const.SUBENTRY_SHUTTER)
        self._covers = {
            subentry.data[const.CONF_COVER]: id_ for id_, subentry in self._shutters.items()
        }
        self._targeted_at: dict[str, datetime] = {}
        self._settling: dict[str, CALLBACK_TYPE] = {}
        self._apply_pending: CALLBACK_TYPE | None = None
        self._applying = asyncio.Lock()
        # The reasons as the interface names them, for the logbook.
        self._names: dict[str, str] = {}
        self._tmax: float | None = None
        self._tmax_day = None
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{const.DOMAIN}.{entry.entry_id}"
        )
        for subentry in self._shutters.values():
            if subentry.data[const.CONF_FACADE] not in self._facades:
                _LOGGER.warning(
                    "The facade of %s was deleted: choose another in its settings", subentry.title
                )

    def _subentries(self, kind: str) -> dict[str, ConfigSubentry]:
        return {
            id_: subentry
            for id_, subentry in self.config_entry.subentries.items()
            if subentry.subentry_type == kind
        }

    async def async_load(self) -> None:
        """What a restart must not forget."""
        stored = await self._store.async_load() or {}
        known = set(self._shutters)
        if season := stored.get("season"):
            self.forced_season = Season(season)
        self.driving = bool(stored.get("driving", False))
        self.targets = {
            id_: int(value) for id_, value in stored.get("targets", {}).items() if id_ in known
        }
        self.locks = _times(stored.get("locks"), known)
        self.days = _times(stored.get("days"), known)
        self.ajar = _times(stored.get("ajar"), known)

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {
                "season": self.forced_season,
                "driving": self.driving,
                "targets": self.targets,
                "locks": {id_: moment.isoformat() for id_, moment in self.locks.items()},
                "days": {id_: moment.isoformat() for id_, moment in self.days.items()},
                "ajar": {id_: moment.isoformat() for id_, moment in self.ajar.items()},
            },
            SAVE_DELAY,
        )

    @callback
    def async_start(self) -> None:
        """Start once Home Assistant has, when the entities have their states."""
        self.config_entry.async_on_unload(async_at_started(self.hass, self._async_started))
        self.config_entry.async_on_unload(self._async_stop)

    @callback
    def _async_stop(self) -> None:
        for cancel in self._settling.values():
            cancel()
        self._settling.clear()
        if self._apply_pending:
            self._apply_pending()
            self._apply_pending = None

    async def _async_started(self, hass: HomeAssistant) -> None:
        unload = self.config_entry.async_on_unload
        self._names = await self._reason_names()
        await self._async_read_forecast()
        self.async_decide()
        unload(async_track_state_change_event(hass, self._inputs(), self._input_changed))
        unload(async_track_state_change_event(hass, list(self._covers), self._cover_changed))
        unload(async_track_time_change(hass, self._tick, second=0))
        unload(async_track_time_interval(hass, self._forecast_due, FORECAST_INTERVAL))
        unload(async_track_time_interval(hass, self._apply_due, APPLY_INTERVAL))
        night = self.settings.night
        unload(
            async_track_time_change(
                hass, self._night, hour=night.hour, minute=night.minute, second=night.second
            )
        )
        unload(self.async_add_listener(self._schedule_apply))
        self._watch_moved()
        self._schedule_apply()

    def _inputs(self) -> list[str]:
        """Every entity a decision reads."""
        used = [SUN, self._options.get(const.CONF_WEATHER), self._options.get(const.CONF_AWAY)]
        for facade in self._facades.values():
            used += [facade.data.get(const.CONF_LIGHT), facade.data.get(const.CONF_SOLAR)]
        for shutter in self._shutters.values():
            used += [
                shutter.data.get(const.CONF_TEMPERATURE),
                shutter.data.get(const.CONF_KEEP_OPEN),
            ]
        return sorted({entity_id for entity_id in used if entity_id})

    @callback
    def _input_changed(self, event: Event[EventStateChangedData]) -> None:
        self.async_decide()

    @callback
    def _tick(self, now: datetime) -> None:
        self.async_decide()

    async def _forecast_due(self, now: datetime) -> None:
        await self._async_read_forecast()
        self.async_decide()

    async def _async_read_forecast(self) -> None:
        """The day's maximum. A failure keeps the one known, for the day it was for."""
        weather = self._options.get(const.CONF_WEATHER)
        today = dt_util.now().date()
        if self._tmax_day != today:
            self._tmax = None
        if not weather:
            return
        try:
            answer = await self.hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": weather, "type": "daily"},
                blocking=True,
                return_response=True,
            )
            forecast = answer[weather]["forecast"]
        except (HomeAssistantError, KeyError, TypeError) as err:
            _LOGGER.debug("No forecast from %s: %s", weather, err)
            return
        if forecast and (tmax := _number(forecast[0].get("temperature"))) is not None:
            self._tmax, self._tmax_day = tmax, today

    @callback
    def async_force_season(self, season: Season | None) -> None:
        """A season chosen by hand, None for the automatic one."""
        self.forced_season = season
        self._save()
        self.async_decide()

    def _value(self, entity_id: str | None) -> float | None:
        state = self.hass.states.get(entity_id) if entity_id else None
        return _number(state.state) if state else None

    def _is_bright(self, facade: ConfigSubentry) -> bool:
        """The facade's own sensors when it has some, else a sky clear enough."""
        data = facade.data
        light, solar = data.get(const.CONF_LIGHT), data.get(const.CONF_SOLAR)
        if light or solar:
            lux, power = self._value(light), self._value(solar)
            return (
                lux is not None
                and lux >= data.get(const.CONF_LIGHT_THRESHOLD, const.DEFAULT_LIGHT_THRESHOLD)
            ) or (
                power is not None
                and power >= data.get(const.CONF_SOLAR_THRESHOLD, const.DEFAULT_SOLAR_THRESHOLD)
            )
        weather = self._options.get(const.CONF_WEATHER)
        state = self.hass.states.get(weather) if weather else None
        clouds = _number(state.attributes.get("cloud_coverage")) if state else None
        return clouds is not None and clouds < self._options.get(
            const.CONF_MAX_CLOUDS, const.DEFAULT_MAX_CLOUDS
        )

    @callback
    def async_decide(self) -> None:
        """Decide for every shutter and tell the entities."""
        tmax = DEFAULT_TMAX if self._tmax is None else self._tmax
        season = self.forced_season or season_of(tmax, self.settings)
        decisions: dict[str, Decision] = {}
        sun = self.hass.states.get(SUN)
        elevation = _number(sun.attributes.get("elevation")) if sun else None
        azimuth = _number(sun.attributes.get("azimuth")) if sun else None
        if elevation is not None and azimuth is not None:
            now = dt_util.now()
            away_entity = self._options.get(const.CONF_AWAY)
            away = is_away(self.hass.states.get(away_entity)) if away_entity else False
            for id_, subentry in self._shutters.items():
                data = subentry.data
                facade = self._facades.get(data[const.CONF_FACADE])
                if facade is None:
                    continue
                kept = data.get(const.CONF_KEEP_OPEN)
                shutter = shutter_from(dict(data), facade.data[const.CONF_AZIMUTH])
                decisions[id_] = decide(
                    shutter,
                    Conditions(
                        now=now,
                        elevation=elevation,
                        azimuth=azimuth,
                        season=season,
                        tmax=tmax,
                        indoor=self._value(data.get(const.CONF_TEMPERATURE)),
                        bright=self._is_bright(facade),
                        away=away,
                        keep_open=keeps_open(self.hass.states.get(kept)) if kept else False,
                        # Shaded: the last position sent was the one against the heat.
                        shading=shutter.heat_position is not None
                        and self.targets.get(id_) == shutter.heat_position,
                        locked_until=self.locks.get(id_),
                        day_advanced_until=self.days.get(id_),
                        ajar_until=self.ajar.get(id_),
                    ),
                    self.settings,
                )
            if not self.driving:
                # Nothing is sent: what is decided stands for what would have been.
                wanted = {
                    id_: decision.position
                    for id_, decision in decisions.items()
                    if decision.position is not None
                }
                if any(self.targets.get(id_) != position for id_, position in wanted.items()):
                    self.targets.update(wanted)
                    self._save()
        plan = Plan(season, self._tmax, decisions)
        if plan != self.data:
            self.async_set_updated_data(plan)

    # Driving.

    @callback
    def async_drive(self, driving: bool) -> None:
        """Start or stop driving the shutters."""
        self.driving = driving
        self._save()
        if driving:
            self._schedule_apply()
        self.async_update_listeners()

    @callback
    def _schedule_apply(self) -> None:
        if self.driving and self._apply_pending is None:
            self._apply_pending = async_call_later(self.hass, APPLY_DELAY, self._apply_now)

    @callback
    def _apply_due(self, now: datetime) -> None:
        self._schedule_apply()

    async def _apply_now(self, now: datetime) -> None:
        self._apply_pending = None
        await self.async_apply()

    async def async_apply(self) -> None:
        """Send each shutter its position, if it is not already there."""
        async with self._applying:
            if not self.driving:
                return
            changed = False
            for id_, subentry in self._shutters.items():
                # Read again at the last moment: a command takes time.
                decision = self.data.decisions.get(id_) if self.data else None
                cover = subentry.data[const.CONF_COVER]
                state = self.hass.states.get(cover)
                if not self.driving or decision is None or decision.position is None:
                    continue
                if state is None or state.state in NOT_READY or self._is_moving(id_, state):
                    continue
                current = _number(state.attributes.get("current_position"))
                if current is None:
                    continue
                wanted, target = decision.position, self.targets.get(id_)
                if abs(wanted - current) <= TOLERANCE:
                    if target != wanted:
                        self._target(id_, wanted)
                        changed = True
                    continue
                moved_by_hand = target is None or abs(current - target) > HAND_GAP
                if moved_by_hand and (
                    id_ in self._settling or dt_util.utcnow() - state.last_changed < RECENT_MOVE
                ):
                    # Maybe in someone's hands: the move is seen first.
                    continue
                self._target(id_, wanted)
                changed = True
                self._log(cover, f"{current:.0f} % → {wanted} % ({self._name(decision.reason)})")
                await self.hass.services.async_call(
                    "cover", "set_cover_position", {"entity_id": cover, "position": wanted}
                )
                await asyncio.sleep(COMMAND_GAP)
            if changed:
                self._save()
                self.async_decide()

    def _is_moving(self, id_: str, state: State) -> bool:
        """Moving, and not merely stuck saying so."""
        if state.state not in MOVING:
            return False
        # A command sent to a stuck shutter may move it without changing its state.
        since = max(state.last_changed, self._targeted_at.get(id_, state.last_changed))
        return dt_util.utcnow() - since < STUCK

    @callback
    def _target(self, id_: str, position: int) -> None:
        self.targets[id_] = position
        self._targeted_at[id_] = dt_util.utcnow()

    def _name(self, reason: str) -> str:
        return self._names.get(reason, reason)

    async def _reason_names(self) -> dict[str, str]:
        prefix = f"component.{const.DOMAIN}.entity.sensor.reason.state."
        names = await async_get_translations(
            self.hass, self.hass.config.language, "entity", {const.DOMAIN}
        )
        return {key.removeprefix(prefix): name for key, name in names.items() if prefix in key}

    @callback
    def _log(self, cover: str, message: str) -> None:
        self.hass.bus.async_fire(
            "logbook_entry",
            {
                "name": "Shutter Planner",
                "message": message,
                "domain": const.DOMAIN,
                "entity_id": cover,
            },
        )

    # Moves by hand.

    @callback
    def _cover_changed(self, event: Event[EventStateChangedData]) -> None:
        """A shutter moved: once it holds still, see whose move it was."""
        id_ = self._covers.get(event.data["entity_id"])
        old, new = event.data["old_state"], event.data["new_state"]
        if not self.driving or id_ is None or new is None:
            return
        before = old.attributes.get("current_position") if old else None
        if new.attributes.get("current_position") == before:
            return
        self._watch(id_)

    @callback
    def _watch_moved(self) -> None:
        """A restart forgets the moves being watched: watch again those away from their target."""
        if not self.driving:
            return
        for cover, id_ in self._covers.items():
            state, target = self.hass.states.get(cover), self.targets.get(id_)
            position = _number(state.attributes.get("current_position")) if state else None
            if position is not None and target is not None and abs(position - target) > HAND_GAP:
                self._watch(id_)

    @callback
    def _watch(self, id_: str) -> None:
        """See whose move it was, once the shutter has held still."""
        if cancel := self._settling.pop(id_, None):
            cancel()
        self._settling[id_] = async_call_later(self.hass, SETTLE, partial(self._settled, id_))

    @callback
    def _settled(self, id_: str, now: datetime) -> None:
        self._settling.pop(id_, None)
        subentry = self._shutters[id_]
        cover = subentry.data[const.CONF_COVER]
        state = self.hass.states.get(cover)
        if not self.driving or state is None or state.state in NOT_READY:
            return
        if self._is_moving(id_, state):
            self._watch(id_)
            return
        position = _number(state.attributes.get("current_position"))
        if position is None:
            return
        position = round(position)
        target = self.targets.get(id_)
        if target is not None and (
            (state.state == STATE_CLOSING and position > target)
            or (state.state == STATE_OPENING and position < target)
        ):
            # Stuck on its way to its target: no hand, the position is to be sent again.
            return
        since = dt_util.utcnow() - self._targeted_at.get(id_, datetime.min.replace(tzinfo=UTC))
        if (target is not None and abs(position - target) <= HAND_GAP) or since <= OWN_MOVE:
            return
        before = self.data.decisions.get(id_) if self.data else None
        local = dt_util.now()
        self._target(id_, position)
        if starts_day(before, position, local):
            self.ajar.pop(id_, None)
            self.days[id_] = dt_util.as_utc(morning_until(local))
            self._log(cover, f"{position} % ({self._name('day')})")
        elif is_set_ajar(before, position, local):
            self.ajar[id_] = dt_util.as_utc(morning_until(local))
            self._log(cover, f"{position} % ({self._name('ajar')})")
        elif ends_ajar(before, position):
            self.ajar.pop(id_, None)
            self._log(cover, f"{position} % ({self._name('night')})")
        else:
            facade = self._facades.get(subentry.data[const.CONF_FACADE])
            azimuth = facade.data[const.CONF_AZIMUTH] if facade else 0
            shutter = shutter_from(dict(subentry.data), azimuth)
            until = left_alone_until(shutter, position, local, self.settings)
            self.locks[id_] = dt_util.as_utc(until)
            self._log(cover, f"{position} % ({self._name('locked')}, {until:%H:%M})")
        self._save()
        self.async_decide()

    @callback
    def _night(self, now: datetime) -> None:
        """Everything closes: the shutters moved by hand are released."""
        if self.driving and self.locks:
            self.async_release()

    @callback
    def async_hold(self, id_: str) -> None:
        """Keep a shutter as it is, until everything closes."""
        local = dt_util.now()
        night = datetime.combine(local.date(), self.settings.night, local.tzinfo)
        if local >= night:
            night += timedelta(days=1)
        self.locks[id_] = dt_util.as_utc(night)
        self._save()
        self.async_decide()

    @callback
    def async_release(self, id_: str | None = None) -> None:
        """Give one shutter, or all of them, back to the plan."""
        if id_ is None:
            self.locks.clear()
            self.ajar.clear()
        else:
            self.locks.pop(id_, None)
            self.ajar.pop(id_, None)
        self._save()
        self.async_decide()

    def held_until(self, id_: str) -> datetime | None:
        until = self.locks.get(id_)
        return until if until is not None and until > dt_util.utcnow() else None
