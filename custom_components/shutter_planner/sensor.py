"""Sensors: the season, and for each shutter the position wanted and the reason."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_COVER, DOMAIN, SUBENTRY_SHUTTER
from .coordinator import ShutterPlannerConfigEntry, ShutterPlannerCoordinator
from .engine import Decision, Reason, Season
from .entity import HouseEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ShutterPlannerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([SeasonSensor(coordinator), ForecastSensor(coordinator)])
    for subentry in entry.subentries.values():
        if subentry.subentry_type == SUBENTRY_SHUTTER:
            async_add_entities(
                [TargetSensor(coordinator, subentry), ReasonSensor(coordinator, subentry)],
                config_subentry_id=subentry.subentry_id,
            )


class SeasonSensor(HouseEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(Season)

    def __init__(self, coordinator: ShutterPlannerCoordinator) -> None:
        super().__init__(coordinator, "season")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.season if self.coordinator.data else None


class ForecastSensor(HouseEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: ShutterPlannerCoordinator) -> None:
        super().__init__(coordinator, "forecast_max")

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.tmax if self.coordinator.data else None


class ShutterSensor(CoordinatorEntity[ShutterPlannerCoordinator], SensorEntity):
    """A sensor of one shutter, on a device of its own."""

    _attr_has_entity_name = True
    key: str

    def __init__(self, coordinator: ShutterPlannerCoordinator, subentry: ConfigSubentry) -> None:
        super().__init__(coordinator)
        self._id = subentry.subentry_id
        self._cover = subentry.data[CONF_COVER]
        self._attr_translation_key = self.key
        self._attr_unique_id = f"{subentry.subentry_id}_{self.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)},
            name=subentry.title,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def decision(self) -> Decision | None:
        return self.coordinator.data.decisions.get(self._id) if self.coordinator.data else None

    @property
    def available(self) -> bool:
        return super().available and self.decision is not None

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        return {CONF_COVER: self._cover}


class TargetSensor(ShutterSensor):
    key = "target"
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self) -> int | None:
        return self.decision.position if self.decision else None


class ReasonSensor(ShutterSensor):
    key = "reason"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(Reason)

    @property
    def native_value(self) -> str | None:
        return self.decision.reason if self.decision else None
