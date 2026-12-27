"""The dashboard card, served by the integration."""

from pathlib import Path
from unittest.mock import AsyncMock, Mock

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
import pytest

from custom_components.shutter_planner import card
from custom_components.shutter_planner.const import DOMAIN


async def test_the_card_is_served_and_loaded(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    load = Mock()
    monkeypatch.setattr(card, "add_extra_js_url", load)
    hass.http = Mock(async_register_static_paths=AsyncMock())
    hass.config.components |= {"frontend", "sun"}
    assert await async_setup_component(hass, DOMAIN, {})

    [[served]] = hass.http.async_register_static_paths.await_args.args
    assert Path(served.path).is_file()
    url = load.call_args.args[1]
    # The version makes browsers fetch the card of each release.
    assert url.startswith(f"{served.url_path}?v=") and not url.endswith("None")


async def test_no_frontend_no_card(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    load = Mock()
    monkeypatch.setattr(card, "add_extra_js_url", load)
    hass.config.components.add("sun")
    assert await async_setup_component(hass, DOMAIN, {})
    load.assert_not_called()
