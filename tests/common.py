"""What the tests share."""

from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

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
