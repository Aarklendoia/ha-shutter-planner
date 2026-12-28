"""The house, then its facades and shutters, each a subentry."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector
import voluptuous as vol

from . import const
from .engine import Room, Settings


def _entity(**config: Any) -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(**config))


def _num(lo: float, hi: float, step: float | str, unit: str | None = None) -> selector.Selector:
    config = selector.NumberSelectorConfig(
        min=lo, max=hi, step=step, mode=selector.NumberSelectorMode.BOX
    )
    if unit:
        config["unit_of_measurement"] = unit
    return selector.NumberSelector(config)


_WEATHER = _entity(
    filter={
        "domain": "weather",
        "supported_features": ["weather.WeatherEntityFeature.FORECAST_DAILY"],
    }
)
_AWAY = _entity(domain=["alarm_control_panel", "person", "input_boolean"])
_KEEP_OPEN = _entity(domain=["cover", "binary_sensor", "input_boolean", "switch"])
_PERCENT = _num(0, 100, 1, "%")


def house_schema() -> vol.Schema:
    d = Settings()
    degrees, celsius = _num(-12, 15, 0.5, "°"), _num(0, 45, 0.5, "°C")
    times = selector.TimeSelector()
    return vol.Schema(
        {
            vol.Optional(const.CONF_WEATHER): _WEATHER,
            vol.Optional(const.CONF_AWAY): _AWAY,
            vol.Required(const.CONF_MORNING, default=d.morning.isoformat()): times,
            vol.Required(const.CONF_BEDROOM_MORNING, default=d.bedroom_morning.isoformat()): times,
            vol.Required(const.CONF_NIGHT, default=d.night.isoformat()): times,
            vol.Required(const.CONF_DAWN_ELEVATION, default=d.dawn_elevation): degrees,
            vol.Required(const.CONF_DUSK_ELEVATION, default=d.dusk_elevation): degrees,
            vol.Required(const.CONF_LATE_DUSK_ELEVATION, default=d.late_dusk_elevation): degrees,
            vol.Required(const.CONF_COOLING_SETPOINT, default=d.cooling_setpoint): celsius,
            vol.Required(const.CONF_HOT_DAY, default=d.hot_day): celsius,
            vol.Required(const.CONF_SUMMER_FROM, default=d.summer_from): celsius,
            vol.Required(const.CONF_WINTER_BELOW, default=d.winter_below): celsius,
            vol.Required(const.CONF_MAX_CLOUDS, default=const.DEFAULT_MAX_CLOUDS): _PERCENT,
            vol.Required(const.CONF_MANUAL_PAUSE, default=const.DEFAULT_MANUAL_PAUSE): _num(
                15, 480, 15, "min"
            ),
            vol.Required(const.CONF_BEDROOM_PAUSE, default=const.DEFAULT_BEDROOM_PAUSE): _num(
                15, 960, 15, "min"
            ),
        }
    )


def house_errors(values: dict[str, Any]) -> dict[str, str]:
    """Settings that cannot work together. The times are ISO strings: they sort."""
    errors = {}
    if values[const.CONF_NIGHT] < "12:00:00":
        # The rules follow the calendar day: after midnight, every hour would be the night.
        errors[const.CONF_NIGHT] = "night_after_midnight"
    for key in (const.CONF_MORNING, const.CONF_BEDROOM_MORNING):
        if values[key] >= "12:00:00":
            errors[key] = "morning_after_noon"
    if values[const.CONF_WINTER_BELOW] > values[const.CONF_SUMMER_FROM]:
        errors[const.CONF_WINTER_BELOW] = "seasons_overlap"
    return errors


class ShutterPlannerConfigFlow(ConfigFlow, domain=const.DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := house_errors(user_input)):
            return self.async_create_entry(title="Shutter Planner", data={}, options=user_input)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(house_schema(), user_input or {}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return ShutterPlannerOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {
            const.SUBENTRY_FACADE: FacadeFlow,
            const.SUBENTRY_SHUTTER: ShutterFlow,
        }


class ShutterPlannerOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := house_errors(user_input)):
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                house_schema(), user_input or self.config_entry.options
            ),
            errors=errors,
        )


class FacadeFlow(ConfigSubentryFlow):
    """A side of the house: where it looks, and how the sun on it is measured."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            return self.async_create_entry(title=user_input.pop(CONF_NAME), data=user_input)
        return self.async_show_form(step_id="user", data_schema=self._schema())

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        if user_input is not None:
            return self.async_update_and_abort(
                self._get_entry(), subentry, title=user_input.pop(CONF_NAME), data=user_input
            )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                self._schema(), {CONF_NAME: subentry.title, **subentry.data}
            ),
        )

    @staticmethod
    def _schema() -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_NAME): selector.TextSelector(),
                vol.Required(const.CONF_AZIMUTH): _num(0, 359, 1, "°"),
                vol.Optional(const.CONF_LIGHT): _entity(
                    domain="sensor", device_class="illuminance"
                ),
                vol.Required(
                    const.CONF_LIGHT_THRESHOLD, default=const.DEFAULT_LIGHT_THRESHOLD
                ): _num(0, 150000, 500, "lx"),
                vol.Optional(const.CONF_SOLAR): _entity(domain="sensor", device_class="power"),
                vol.Required(
                    const.CONF_SOLAR_THRESHOLD, default=const.DEFAULT_SOLAR_THRESHOLD
                ): _num(0, 100000, "any"),
            }
        )


class ShutterFlow(ConfigSubentryFlow):
    """A shutter: its window, and the rules that hold for it."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if not self._facades():
            return self.async_abort(reason="no_facade")
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := self._errors(user_input)):
            return self.async_create_entry(
                title=self._title(user_input),
                data=user_input,
                unique_id=user_input[const.CONF_COVER],
            )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(self._schema(), user_input or {}),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None and not (
            errors := self._errors(user_input, subentry.subentry_id)
        ):
            return self.async_update_and_abort(
                self._get_entry(),
                subentry,
                title=self._title(user_input),
                data=user_input,
                unique_id=user_input[const.CONF_COVER],
            )
        shown = user_input or {CONF_NAME: subentry.title, **subentry.data}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(self._schema(), shown),
            errors=errors,
        )

    def _facades(self) -> list[selector.SelectOptionDict]:
        return [
            selector.SelectOptionDict(value=id_, label=subentry.title)
            for id_, subentry in self._get_entry().subentries.items()
            if subentry.subentry_type == const.SUBENTRY_FACADE
        ]

    def _errors(self, values: dict[str, Any], own_id: str | None = None) -> dict[str, str]:
        errors = {}
        if any(
            subentry.unique_id == values[const.CONF_COVER] and id_ != own_id
            for id_, subentry in self._get_entry().subentries.items()
        ):
            errors[const.CONF_COVER] = "already_planned"
        if values[const.CONF_SUMMER_SHADE] and values.get(const.CONF_HEAT_POSITION) is None:
            errors[const.CONF_HEAT_POSITION] = "shade_needs_position"
        return errors

    def _title(self, values: dict[str, Any]) -> str:
        """The name given, else the cover's. The name is the title, not a setting."""
        if name := values.pop(CONF_NAME, None):
            return name
        state = self.hass.states.get(values[const.CONF_COVER])
        return state.name if state else values[const.CONF_COVER]

    def _schema(self) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(const.CONF_COVER): _entity(domain="cover"),
                vol.Optional(CONF_NAME): selector.TextSelector(),
                vol.Required(const.CONF_FACADE): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=self._facades(), mode=selector.SelectSelectorMode.DROPDOWN
                    )
                ),
                vol.Required(const.CONF_ROOM, default=Room.LIVING.value): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[room.value for room in Room], translation_key="room"
                    )
                ),
                vol.Required(const.CONF_UPPER_FLOOR, default=False): selector.BooleanSelector(),
                vol.Optional(const.CONF_TEMPERATURE): _entity(
                    domain="sensor", device_class="temperature"
                ),
                vol.Optional(const.CONF_HEAT_POSITION): _PERCENT,
                vol.Required(const.CONF_SUMMER_SHADE, default=False): selector.BooleanSelector(),
                vol.Optional(const.CONF_KEEP_OPEN): _KEEP_OPEN,
                vol.Required(const.CONF_LATE_EVENING, default=False): selector.BooleanSelector(),
                vol.Required(const.CONF_EVENING_POSITION, default=0): _PERCENT,
            }
        )
