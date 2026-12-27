"""What the entities share."""

from __future__ import annotations

from homeassistant.config_entries import ConfigSubentry
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_COVER, DOMAIN
from .coordinator import ShutterPlannerCoordinator
from .engine import Decision


class HouseEntity(CoordinatorEntity[ShutterPlannerCoordinator]):
    """An entity of the whole house."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ShutterPlannerCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Shutter Planner",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def _async_admin_only(self) -> None:
        """Refuse a user who is not an administrator; an automation acts for no user."""
        if (context := self._context) is None or context.user_id is None:
            return
        user = await self.hass.auth.async_get_user(context.user_id)
        if user is None or not user.is_admin:
            raise Unauthorized(context=context, entity_id=self.entity_id)


class ShutterEntity(CoordinatorEntity[ShutterPlannerCoordinator]):
    """An entity of one shutter, on a device of its own."""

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
