"""The integration in Home Assistant."""

from datetime import datetime
import json
from pathlib import Path
from types import MappingProxyType
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState, ConfigSubentryData
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.shutter_planner.const import DOMAIN

PARIS = ZoneInfo("Europe/Paris")
HOUSE = {"weather": "weather.home", "away": "alarm_control_panel.home"}
EAST = "east_id"
KITCHEN = {
    "cover": "cover.kitchen",
    "facade": EAST,
    "room": "living",
    "upper_floor": False,
    "temperature": "sensor.kitchen",
    "heat_position": 30,
    "summer_shade": False,
    "keep_open": "cover.awning",
    "late_evening": True,
    "evening_position": 30,
}
TARGET, REASON = "sensor.kitchen_position_wanted", "sensor.kitchen_reason"


def sun(hass: HomeAssistant, elevation: float, azimuth: float) -> None:
    hass.states.async_set("sun.sun", "x", {"elevation": elevation, "azimuth": azimuth})


@pytest.fixture
async def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    """A summer morning, the sun on the kitchen."""
    await hass.config.async_set_time_zone("Europe/Paris")
    freezer.move_to(datetime(2026, 7, 15, 10, 0, 30, tzinfo=PARIS))
    hass.config.components.add("sun")
    sun(hass, 40, 100)
    hass.states.async_set("weather.home", "sunny", {"cloud_coverage": 0})
    hass.states.async_set("alarm_control_panel.home", "disarmed")
    hass.states.async_set("sensor.kitchen", "22")
    hass.states.async_set("sensor.lux", "40000")
    hass.states.async_set("cover.awning", "closed", {"current_position": 0})
    hass.states.async_set("cover.kitchen", "open", {"current_position": 100})

    async def forecast(call: ServiceCall) -> dict:
        return {"weather.home": {"forecast": [{"temperature": 25}, {"temperature": 35}]}}

    hass.services.async_register(
        "weather", "get_forecasts", forecast, supports_response=SupportsResponse.ONLY
    )


def entry_with(*shutters: dict, facade: dict | None = None, facade_id: str = EAST):
    return MockConfigEntry(
        domain=DOMAIN,
        options=HOUSE,
        subentries_data=[
            ConfigSubentryData(
                subentry_id=facade_id,
                subentry_type="facade",
                title="East",
                unique_id=None,
                data=facade or {"azimuth": 90, "light_sensor": "sensor.lux"},
            ),
            *(
                ConfigSubentryData(
                    subentry_type="shutter", title="Kitchen", unique_id=s["cover"], data=s
                )
                for s in shutters
            ),
        ],
    )


async def start(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def told(hass: HomeAssistant) -> tuple[str, str]:
    return hass.states.get(TARGET).state, hass.states.get(REASON).state


async def test_follows_its_inputs_and_drives_nothing(
    hass: HomeAssistant, house, caplog: pytest.LogCaptureFixture
) -> None:
    calls = [
        async_mock_service(hass, "cover", service)
        for service in ("set_cover_position", "open_cover", "close_cover")
    ]
    await start(hass, entry_with(KITCHEN))
    assert told(hass) == ("100", "day")
    assert hass.states.get("sensor.shutter_planner_season").state == "summer"
    assert hass.states.get("sensor.shutter_planner_forecast_maximum").state == "25.0"

    hass.states.async_set("sensor.kitchen", "24")
    await hass.async_block_till_done()
    assert told(hass) == ("30", "heat")
    # A cloud: shaded, it stays so.
    hass.states.async_set("sensor.lux", "5000")
    await hass.async_block_till_done()
    assert told(hass) == ("30", "heat")
    hass.states.async_set("cover.awning", "open", {"current_position": 80})
    await hass.async_block_till_done()
    assert told(hass) == ("100", "kept_open")
    # Forgotten since: the cloud counts again.
    hass.states.async_set("cover.awning", "closed", {"current_position": 0})
    await hass.async_block_till_done()
    assert told(hass) == ("100", "day")
    hass.states.async_set("alarm_control_panel.home", "armed_away")
    await hass.async_block_till_done()
    assert told(hass) == ("30", "away_sun")

    assert not any(calls)
    assert "deprecated" not in caplog.text


async def test_the_time_alone_is_followed(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory
) -> None:
    sun(hass, 5, 290)
    freezer.move_to(datetime(2026, 7, 15, 22, 59, 30, tzinfo=PARIS))
    await start(hass, entry_with(KITCHEN))
    assert told(hass) == ("100", "day")
    freezer.move_to(datetime(2026, 7, 15, 23, 0, 1, tzinfo=PARIS))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert told(hass) == ("0", "night")


async def test_clouds_stand_in_for_a_missing_sensor(hass: HomeAssistant, house) -> None:
    hass.states.async_set("sensor.kitchen", "24")
    await start(hass, entry_with(KITCHEN, facade={"azimuth": 90}))
    assert told(hass) == ("30", "heat")


async def test_cloudy_without_a_sensor(hass: HomeAssistant, house) -> None:
    hass.states.async_set("sensor.kitchen", "24")
    hass.states.async_set("weather.home", "cloudy", {"cloud_coverage": 90})
    await start(hass, entry_with(KITCHEN, facade={"azimuth": 90}))
    assert told(hass) == ("100", "day")


async def test_no_sun_or_no_facade_no_decision(hass: HomeAssistant, house) -> None:
    await start(hass, entry_with(KITCHEN, facade_id="another"))
    assert told(hass) == ("unavailable", "unavailable")


async def test_season_chosen_by_hand_outlives_a_restart(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, hass_storage
) -> None:
    entry = entry_with(KITCHEN)
    await start(hass, entry)
    select = "select.shutter_planner_season_choice"
    assert hass.states.get(select).state == "auto"
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select, "option": "winter"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get("sensor.shutter_planner_season").state == "winter"
    freezer.tick(15)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(select).state == "winter"

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert f"{DOMAIN}.{entry.entry_id}" not in hass_storage


async def test_a_failing_forecast_is_not_fatal(hass: HomeAssistant, house) -> None:
    hass.services.async_remove("weather", "get_forecasts")
    await start(hass, entry_with(KITCHEN))
    assert told(hass) == ("100", "day")
    assert hass.states.get("sensor.shutter_planner_season").state == "mid_season"


async def test_flows(hass: HomeAssistant, house) -> None:
    """The house, a facade, a shutter, then a change: all by the forms."""
    manager = hass.config_entries
    form = await manager.flow.async_init(DOMAIN, context={"source": "user"})
    assert form["type"] is FlowResultType.FORM
    late = {**HOUSE, "night": "00:30:00"}
    refused = await manager.flow.async_configure(form["flow_id"], late)
    assert refused["errors"] == {"night": "night_after_midnight"}
    done = await manager.flow.async_configure(form["flow_id"], HOUSE)
    assert done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = done["result"]
    assert entry.state is ConfigEntryState.LOADED

    sub = manager.subentries
    shutter = (entry.entry_id, "shutter")
    early = await sub.async_init(shutter, context={"source": "user"})
    assert early["reason"] == "no_facade"

    form = await sub.async_init((entry.entry_id, "facade"), context={"source": "user"})
    await sub.async_configure(form["flow_id"], {"name": "East", "azimuth": 90})
    await hass.async_block_till_done()
    (facade_id,) = entry.subentries

    values = {"cover": "cover.kitchen", "facade": facade_id, "summer_shade": True}
    form = await sub.async_init(shutter, context={"source": "user"})
    refused = await sub.async_configure(form["flow_id"], values)
    assert refused["errors"] == {"heat_position": "shade_needs_position"}
    done = await sub.async_configure(form["flow_id"], values | {"heat_position": 10})
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["title"] == "kitchen"
    await hass.async_block_till_done()
    assert told(hass) == ("10", "summer_shade")

    form = await sub.async_init(shutter, context={"source": "user"})
    twice = await sub.async_configure(form["flow_id"], values | {"heat_position": 10})
    assert twice["errors"] == {"cover": "already_planned"}

    (shutter_id,) = set(entry.subentries) - {facade_id}
    form = await sub.async_init(
        shutter, context={"source": "reconfigure", "subentry_id": shutter_id}
    )
    done = await sub.async_configure(
        form["flow_id"],
        {"cover": "cover.kitchen", "name": "Kitchen", "facade": facade_id, "summer_shade": False},
    )
    assert done["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert "heat_position" not in entry.subentries[shutter_id].data
    assert told(hass) == ("100", "day")
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert {d.name for d in devices} == {"Shutter Planner", "Kitchen"}

    form = await manager.options.async_init(entry.entry_id)
    done = await manager.options.async_configure(form["flow_id"], {"night": "22:00:00"})
    await hass.async_block_till_done()
    assert isinstance(entry.options, MappingProxyType)
    assert entry.options["night"] == "22:00:00"
    assert "weather" not in entry.options


def test_translations_match() -> None:
    root = Path(__file__).parent.parent / "custom_components" / DOMAIN

    def keys(value, path=()):
        if isinstance(value, dict):
            return {k for key, v in value.items() for k in keys(v, (*path, key))}
        return {path}

    strings = json.loads((root / "strings.json").read_text())
    assert json.loads((root / "translations/en.json").read_text()) == strings
    assert keys(json.loads((root / "translations/fr.json").read_text())) == keys(strings)
