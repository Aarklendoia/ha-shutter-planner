"""Fixtures for the Home Assistant tests."""

from datetime import datetime

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
import pytest

from tests.common import PARIS, sun


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components/ in every test."""
    yield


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
