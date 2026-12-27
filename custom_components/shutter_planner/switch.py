"""Driving the shutters, and keeping one as it is."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_COVER, SUBENTRY_SHUTTER
from .coordinator import ShutterPlannerConfigEntry, ShutterPlannerCoordinator
from .entity import HouseEntity, ShutterEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ShutterPlannerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([DriveSwitch(coordinator)])
    for subentry in entry.subentries.values():
        if subentry.subentry_type == SUBENTRY_SHUTTER:
            async_add_entities(
                [HoldSwitch(coordinator, subentry)], config_subentry_id=subentry.subentry_id
            )


class DriveSwitch(HouseEntity, SwitchEntity):
    """Off, the shutters are only planned; on, they are moved."""

    def __init__(self, coordinator: ShutterPlannerCoordinator) -> None:
        super().__init__(coordinator, "drive")

    @property
    def is_on(self) -> bool:
        return self.coordinator.driving

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_admin_only()
        self.coordinator.async_drive(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_admin_only()
        self.coordinator.async_drive(False)


class HoldSwitch(ShutterEntity, SwitchEntity):
    """On, the shutter is left as it is: by hand, or until everything closes."""

    key = "hold"

    @property
    def is_on(self) -> bool:
        return self.coordinator.held_until(self._id) is not None

    @property
    def extra_state_attributes(self) -> dict[str, datetime | str | None]:
        return {CONF_COVER: self._cover, "until": self.coordinator.held_until(self._id)}

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.async_hold(self._id)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.async_release(self._id)
