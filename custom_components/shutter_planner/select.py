"""The season, automatic or chosen by hand."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SEASON_AUTO
from .coordinator import ShutterPlannerConfigEntry, ShutterPlannerCoordinator
from .engine import Season
from .entity import HouseEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ShutterPlannerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([SeasonSelect(entry.runtime_data)])


class SeasonSelect(HouseEntity, SelectEntity):
    _attr_options = [SEASON_AUTO, *Season]

    def __init__(self, coordinator: ShutterPlannerCoordinator) -> None:
        super().__init__(coordinator, "season_choice")

    @property
    def current_option(self) -> str:
        return self.coordinator.forced_season or SEASON_AUTO

    async def async_select_option(self, option: str) -> None:
        await self._async_admin_only()
        self.coordinator.async_force_season(None if option == SEASON_AUTO else Season(option))
        self.async_write_ha_state()
