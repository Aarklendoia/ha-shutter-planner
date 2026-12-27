"""Give every shutter back to the plan."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ShutterPlannerConfigEntry, ShutterPlannerCoordinator
from .entity import HouseEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ShutterPlannerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([ReleaseButton(entry.runtime_data)])


class ReleaseButton(HouseEntity, ButtonEntity):
    def __init__(self, coordinator: ShutterPlannerCoordinator) -> None:
        super().__init__(coordinator, "release_all")

    async def async_press(self) -> None:
        await self._async_admin_only()
        self.coordinator.async_release()
