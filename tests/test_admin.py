"""The controls of the house are for administrators, the padlocks for everyone."""

from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized
import pytest
from pytest_homeassistant_custom_component.common import MockUser, async_mock_service

from tests.common import KITCHEN, entry_with, start

DRIVE = "switch.shutter_planner_drive_the_shutters"
SEASON = "select.shutter_planner_season_choice"
RELEASE = "button.shutter_planner_release_all_shutters"
HOLD = "switch.kitchen_keep_as_is"


async def acting_as(hass: HomeAssistant, group_id: str) -> Context:
    group = await hass.auth.async_get_group(group_id)
    return Context(user_id=MockUser(groups=[group]).add_to_hass(hass).id)


async def act(hass: HomeAssistant, context: Context | None, action: str, entity_id: str, **data):
    domain, service = action.split(".")
    await hass.services.async_call(
        domain, service, {"entity_id": entity_id, **data}, blocking=True, context=context
    )
    await hass.async_block_till_done()


def states(hass: HomeAssistant) -> list[str]:
    return [hass.states.get(entity_id).state for entity_id in (DRIVE, SEASON, HOLD)]


@pytest.fixture(autouse=True)
async def planned(hass: HomeAssistant, house) -> None:
    async_mock_service(hass, "cover", "set_cover_position")
    await start(hass, entry_with(KITCHEN))


@pytest.mark.parametrize("group_id", [GROUP_ID_ADMIN, None], ids=["admin", "automation"])
async def test_allowed(hass: HomeAssistant, group_id: str | None) -> None:
    context = await acting_as(hass, group_id) if group_id else None
    await act(hass, context, "switch.turn_on", DRIVE)
    await act(hass, context, "select.select_option", SEASON, option="winter")
    await act(hass, context, "switch.turn_on", HOLD)
    assert states(hass) == ["on", "winter", "on"]
    await act(hass, context, "button.press", RELEASE)
    await act(hass, context, "switch.turn_off", DRIVE)
    assert states(hass) == ["off", "winter", "off"]


async def test_refused_to_other_users(hass: HomeAssistant) -> None:
    user = await acting_as(hass, GROUP_ID_USER)
    # The padlock is theirs.
    await act(hass, user, "switch.turn_on", HOLD)
    assert states(hass) == ["off", "auto", "on"]

    refused = [
        ("switch.turn_on", DRIVE, {}),
        ("switch.toggle", DRIVE, {}),
        ("select.select_option", SEASON, {"option": "winter"}),
        ("button.press", RELEASE, {}),
    ]
    for action, entity_id, data in refused:
        with pytest.raises(Unauthorized):
            await act(hass, user, action, entity_id, **data)
    assert states(hass) == ["off", "auto", "on"]

    await act(hass, None, "switch.turn_on", DRIVE)
    with pytest.raises(Unauthorized):
        await act(hass, user, "switch.turn_off", DRIVE)
    assert states(hass) == ["on", "auto", "on"]

    await act(hass, user, "switch.turn_off", HOLD)
    assert states(hass) == ["on", "auto", "off"]


async def test_refused_to_an_unknown_user(hass: HomeAssistant) -> None:
    with pytest.raises(Unauthorized):
        await act(hass, Context(user_id="gone"), "switch.turn_on", DRIVE)
    assert states(hass)[0] == "off"
