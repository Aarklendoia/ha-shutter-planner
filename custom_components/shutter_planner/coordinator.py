"""Read the house, decide for every shutter. Nothing is driven here."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import STATE_HOME, STATE_ON, STATE_OPEN, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import const
from .engine import (
    DEFAULT_TMAX,
    SHADING,
    Conditions,
    Decision,
    Room,
    Season,
    Settings,
    Shutter,
    decide,
    season_of,
)

_LOGGER = logging.getLogger(__name__)

SUN = "sun.sun"
FORECAST_INTERVAL = timedelta(minutes=30)
STORAGE_VERSION = 1
SAVE_DELAY = 10
# An awning is out beyond this position.
AWNING_OUT = 5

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
    """Decides again when an input changes, and every minute."""

    config_entry: ShutterPlannerConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ShutterPlannerConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=const.DOMAIN)
        self.settings = settings_from(dict(entry.options))
        self.forced_season: Season | None = None
        self._options = entry.options
        self._facades = self._subentries(const.SUBENTRY_FACADE)
        self._shutters = self._subentries(const.SUBENTRY_SHUTTER)
        self._shading: set[str] = set()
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
        """What a restart must not forget: the season chosen, the shutters shaded."""
        stored = await self._store.async_load() or {}
        if season := stored.get("season"):
            self.forced_season = Season(season)
        self._shading = set(stored.get("shading", ())) & set(self._shutters)

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {"season": self.forced_season, "shading": sorted(self._shading)}, SAVE_DELAY
        )

    @callback
    def async_start(self) -> None:
        """Start once Home Assistant has, when the entities have their states."""
        self.config_entry.async_on_unload(async_at_started(self.hass, self._async_started))

    async def _async_started(self, hass: HomeAssistant) -> None:
        unload = self.config_entry.async_on_unload
        await self._async_read_forecast()
        self.async_decide()
        unload(async_track_state_change_event(hass, self._inputs(), self._input_changed))
        unload(async_track_time_change(hass, self._tick, second=0))
        unload(async_track_time_interval(hass, self._forecast_due, FORECAST_INTERVAL))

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
                decisions[id_] = decide(
                    shutter_from(dict(data), facade.data[const.CONF_AZIMUTH]),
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
                        shading=id_ in self._shading,
                    ),
                    self.settings,
                )
            shading = {id_ for id_, decision in decisions.items() if decision.reason in SHADING}
            if shading != self._shading:
                self._shading = shading
                self._save()
        plan = Plan(season, self._tmax, decisions)
        if plan != self.data:
            self.async_set_updated_data(plan)
