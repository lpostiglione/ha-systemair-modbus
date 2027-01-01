"""The filter reset of a Systemair unit."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import REG_FILTER_DAYS
from .coordinator import SystemairConfigEntry, SystemairCoordinator
from .entity import SystemairEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SystemairConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the filter reset."""
    async_add_entities([SystemairFilterReplaced(entry.runtime_data)])


class SystemairFilterReplaced(SystemairEntity, ButtonEntity):
    """Starts the count of days since the filter was changed again."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: SystemairCoordinator) -> None:
        """Initialize the button."""
        super().__init__(coordinator, "Filter replaced", "filter_replaced")

    async def async_press(self) -> None:
        """Set the days to 0."""
        await self.coordinator.async_write_register(REG_FILTER_DAYS, 0)
