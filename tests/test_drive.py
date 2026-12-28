"""Driving the shutters, and leaving alone those moved by hand."""

from datetime import datetime, timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import Event, HomeAssistant, ServiceCall
import pytest
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.shutter_planner import coordinator
from tests.common import KITCHEN, PARIS, entry_with, start, sun, told

DRIVE = "switch.shutter_planner_drive_the_shutters"
HOLD = "switch.kitchen_keep_as_is"
RELEASE = "button.shutter_planner_release_all_shutters"
COVER = "cover.kitchen"


@pytest.fixture(autouse=True)
def no_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    """No pause between two commands."""
    monkeypatch.setattr(coordinator, "COMMAND_GAP", 0)


@pytest.fixture
def commands(hass: HomeAssistant) -> list[ServiceCall]:
    return async_mock_service(hass, "cover", "set_cover_position")


async def later(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def at(hass: HomeAssistant, freezer: FrozenDateTimeFactory, moment: datetime) -> None:
    freezer.move_to(moment)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def drive(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.services.async_call("switch", "turn_on", {"entity_id": DRIVE}, blocking=True)
    await later(hass, freezer, coordinator.APPLY_DELAY + 1)


async def move(hass: HomeAssistant, freezer: FrozenDateTimeFactory, position: int) -> None:
    """The shutter moves, by hand or not, then holds still."""
    hass.states.async_set(COVER, "open" if position else "closed", {"current_position": position})
    await later(hass, freezer, coordinator.SETTLE + 1)


def sent(commands: list[ServiceCall]) -> list[int]:
    return [call.data["position"] for call in commands]


async def test_drives_once_asked_to(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    logbook: list[Event] = async_capture_events(hass, "logbook_entry")
    hass.states.async_set("sensor.kitchen", "24")
    await start(hass, entry_with(KITCHEN))
    assert told(hass) == ("30", "heat")
    await later(hass, freezer, 120)
    assert hass.states.get(DRIVE).state == "off"
    assert not commands

    await drive(hass, freezer)
    assert sent(commands) == [30]
    assert logbook[-1].data["entity_id"] == COVER
    assert logbook[-1].data["message"].startswith("100 % → 30 %")
    # The shutter gets there: its own move, not one by hand.
    await move(hass, freezer, 30)
    assert told(hass) == ("30", "heat")
    # Applied again later: already there.
    await later(hass, freezer, 600)
    assert sent(commands) == [30]


async def test_close_enough_is_there(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    hass.states.async_set(COVER, "open", {"current_position": 98})
    await start(hass, entry_with(KITCHEN))
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    assert told(hass) == ("100", "day")
    assert not commands


async def test_a_shutter_moved_by_hand_is_left_alone(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    await start(hass, entry_with(KITCHEN))
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    moved_at = datetime.now(PARIS)

    await move(hass, freezer, 50)
    assert told(hass)[1] == "locked"
    hold = hass.states.get(HOLD)
    assert hold.state == "on"
    assert hold.attributes["until"] > moved_at + timedelta(hours=2)
    await later(hass, freezer, 600)
    assert not commands

    # Two hours later, back to the plan.
    await later(hass, freezer, 2 * 3600)
    await later(hass, freezer, coordinator.APPLY_DELAY + 1)
    assert told(hass) == ("100", "day")
    assert sent(commands) == [100]


async def test_not_driving_sees_no_hand(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    await start(hass, entry_with(KITCHEN))
    await later(hass, freezer, 120)
    await move(hass, freezer, 50)
    assert told(hass) == ("100", "day")
    assert not commands


async def test_opened_in_the_morning_its_day_begins(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    freezer.move_to(datetime(2026, 7, 15, 8, 0, tzinfo=PARIS))
    hass.states.async_set(COVER, "closed", {"current_position": 0})
    await start(hass, entry_with({**KITCHEN, "room": "bedroom"}))
    assert told(hass) == ("0", "night")
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    assert not commands

    await move(hass, freezer, 100)
    assert told(hass) == ("100", "day")
    assert hass.states.get(HOLD).state == "off"
    await later(hass, freezer, 600)
    assert not commands


async def test_set_ajar_it_waits_for_dawn(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    freezer.move_to(datetime(2026, 7, 15, 7, 0, tzinfo=PARIS))
    sun(hass, -10, 60)
    hass.states.async_set(COVER, "closed", {"current_position": 0})
    entry = entry_with(KITCHEN)
    await start(hass, entry)
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    await move(hass, freezer, 30)
    assert told(hass) == ("unknown", "ajar")

    # The hour of opening passes, still dark, and a restart: left ajar.
    await at(hass, freezer, datetime(2026, 7, 15, 7, 45, tzinfo=PARIS))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await later(hass, freezer, 600)
    await later(hass, freezer, coordinator.APPLY_DELAY + 1)
    assert told(hass) == ("unknown", "ajar")
    assert not commands

    sun(hass, 0, 65)
    await hass.async_block_till_done()
    await later(hass, freezer, coordinator.APPLY_DELAY + 1)
    assert told(hass) == ("100", "day")
    assert sent(commands) == [100]


async def test_closed_again_after_ajar_its_night_goes_on(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    freezer.move_to(datetime(2026, 7, 15, 7, 0, tzinfo=PARIS))
    sun(hass, -10, 60)
    hass.states.async_set(COVER, "closed", {"current_position": 0})
    await start(hass, entry_with(KITCHEN))
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    await move(hass, freezer, 30)
    await move(hass, freezer, 0)
    assert told(hass) == ("0", "night")
    assert hass.states.get(HOLD).state == "off"
    assert not commands

    await at(hass, freezer, datetime(2026, 7, 15, 7, 45, tzinfo=PARIS))
    sun(hass, 0, 65)
    await hass.async_block_till_done()
    await later(hass, freezer, coordinator.APPLY_DELAY + 1)
    assert sent(commands) == [100]


async def test_a_bedroom_closed_in_the_day_rests_longer(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    await start(hass, entry_with({**KITCHEN, "room": "bedroom"}))
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    await move(hass, freezer, 0)
    until = hass.states.get(HOLD).attributes["until"]
    assert until == datetime.now(PARIS) + timedelta(hours=4)
    await later(hass, freezer, 3 * 3600)
    assert told(hass)[1] == "locked"
    assert not commands

    # Its pause over, back to the plan.
    await later(hass, freezer, 3600)
    assert told(hass)[1] != "locked"


async def test_the_pause_of_a_closed_bedroom_is_a_setting(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    entry = entry_with({**KITCHEN, "room": "bedroom"})
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options={**entry.options, "bedroom_pause": 90})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    await move(hass, freezer, 0)
    until = hass.states.get(HOLD).attributes["until"]
    assert until == datetime.now(PARIS) + timedelta(minutes=90)


async def test_everything_closes_and_hands_are_released(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    await start(hass, entry_with(KITCHEN))
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    await hass.services.async_call("switch", "turn_on", {"entity_id": HOLD}, blocking=True)
    assert told(hass)[1] == "locked"

    await at(hass, freezer, datetime(2026, 7, 15, 23, 0, 0, tzinfo=PARIS))
    await later(hass, freezer, coordinator.APPLY_DELAY + 1)
    assert hass.states.get(HOLD).state == "off"
    assert told(hass) == ("0", "night")
    assert sent(commands) == [0]


async def test_kept_as_is_then_released(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    hass.states.async_set("sensor.kitchen", "24")
    await start(hass, entry_with(KITCHEN))
    await later(hass, freezer, 120)
    await hass.services.async_call("switch", "turn_on", {"entity_id": HOLD}, blocking=True)
    hold = hass.states.get(HOLD)
    assert hold.state == "on"
    assert hold.attributes["until"] == datetime(2026, 7, 15, 23, 0, tzinfo=PARIS)
    await drive(hass, freezer)
    assert told(hass) == ("unknown", "locked")
    assert not commands

    await hass.services.async_call("button", "press", {"entity_id": RELEASE}, blocking=True)
    await later(hass, freezer, coordinator.APPLY_DELAY + 1)
    assert told(hass) == ("30", "heat")
    assert sent(commands) == [30]


async def test_driving_outlives_a_restart(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    entry = entry_with(KITCHEN)
    await start(hass, entry)
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    await move(hass, freezer, 50)
    await later(hass, freezer, 15)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(DRIVE).state == "on"
    assert hass.states.get(HOLD).state == "on"
    assert told(hass)[1] == "locked"


async def test_a_move_by_hand_outlives_a_restart(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    entry = entry_with({**KITCHEN, "room": "bedroom"})
    await start(hass, entry)
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    # Closed for a nap, and a restart before the move is recognised.
    hass.states.async_set(COVER, "closed", {"current_position": 0})
    await later(hass, freezer, 15)
    assert hass.states.get(HOLD).state == "off"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    await later(hass, freezer, coordinator.SETTLE + 1)
    until = hass.states.get(HOLD).attributes["until"]
    assert until == datetime.now(PARIS) + timedelta(hours=4)
    await later(hass, freezer, 600)
    await later(hass, freezer, coordinator.APPLY_DELAY + 1)
    assert not commands


async def test_nothing_is_sent_while_a_move_is_being_recognised(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    entry = entry_with(KITCHEN)
    await start(hass, entry)
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    # Lowered in part: still "open", so the state's last change is an old one.
    hass.states.async_set(COVER, "open", {"current_position": 50})
    await later(hass, freezer, 5)
    await entry.runtime_data.async_apply()
    assert not commands
    await later(hass, freezer, coordinator.SETTLE + 1)
    assert told(hass)[1] == "locked"


async def test_a_shutter_stuck_moving_still_closes_for_the_night(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    await start(hass, entry_with(KITCHEN))
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    # Open, but the end of its move was never told.
    hass.states.async_set(COVER, "opening", {"current_position": 100})
    await at(hass, freezer, datetime(2026, 7, 15, 23, 0, 0, tzinfo=PARIS))
    await later(hass, freezer, coordinator.APPLY_DELAY + 1)
    assert sent(commands) == [0]


async def test_a_shutter_stuck_on_its_way_is_sent_again(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    entry = entry_with(KITCHEN)
    await start(hass, entry)
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    await at(hass, freezer, datetime(2026, 7, 15, 23, 0, 0, tzinfo=PARIS))
    await later(hass, freezer, coordinator.APPLY_DELAY + 1)
    assert sent(commands) == [0]

    hass.states.async_set(COVER, "closing", {"current_position": 50})
    # Moving, as far as anyone knows: nothing is sent.
    await later(hass, freezer, 60)
    await entry.runtime_data.async_apply()
    assert sent(commands) == [0]
    # Too long: it is stuck, and not in someone's hands.
    for _ in range(4):
        await later(hass, freezer, coordinator.SETTLE + 1)
    assert hass.states.get(HOLD).state == "off"
    await entry.runtime_data.async_apply()
    assert sent(commands) == [0, 0]
    # That command has its time too, though the state never changed.
    await later(hass, freezer, 60)
    await entry.runtime_data.async_apply()
    assert sent(commands) == [0, 0]


async def test_a_move_by_hand_stuck_moving_is_left_alone(
    hass: HomeAssistant, house, freezer: FrozenDateTimeFactory, commands: list[ServiceCall]
) -> None:
    await start(hass, entry_with(KITCHEN))
    await later(hass, freezer, 120)
    await drive(hass, freezer)
    hass.states.async_set(COVER, "closing", {"current_position": 50})
    for _ in range(5):
        await later(hass, freezer, coordinator.SETTLE + 1)
    assert told(hass)[1] == "locked"
    await later(hass, freezer, 600)
    await later(hass, freezer, coordinator.APPLY_DELAY + 1)
    assert not commands
