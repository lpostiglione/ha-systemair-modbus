"""Base for all Systemair entities."""

from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    DEFAULT_NAME,
    DOMAIN,
    REG_SYSTEM_PROG_V_HIGH,
    REG_SYSTEM_TYPE,
    SYSTEM_TYPE_MAP,
)
from .coordinator import SystemairCoordinator


def version(data: dict[int, int], first: int) -> str:
    """Return the version in three registers: high, middle, low."""
    return f"{data[first]}.{data[first + 1]}.{data[first + 2]}"


class SystemairEntity(CoordinatorEntity[SystemairCoordinator]):
    """Common base. Unavailable while the last poll failed, instead of showing old values."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SystemairCoordinator, name: str, unique_suffix: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_name = name
        self._attr_unique_id = f"systemair_{entry.entry_id}_{unique_suffix}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"systemair_{entry.entry_id}")},
            name=entry.title or DEFAULT_NAME,
            manufacturer="Systemair",
            model=SYSTEM_TYPE_MAP.get(coordinator.data[REG_SYSTEM_TYPE], "Unknown"),
            sw_version=version(coordinator.data, REG_SYSTEM_PROG_V_HIGH),
        )

    async def _async_ask_unit(self) -> None:
        """Poll before a command that depends on the state: the panel can have changed it."""
        await self.coordinator.async_refresh()
        if not self.coordinator.last_update_success:
            raise HomeAssistantError("The ventilation unit does not answer")
