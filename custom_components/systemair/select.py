"""The heating level of a Systemair unit."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import REG_HC_TEMP_LVL
from .coordinator import SystemairConfigEntry, SystemairCoordinator
from .entity import SystemairEntity

# The level in the unit is the position in this list. Automations use these texts.
OPTIONS = ["Off", "15 °C", "16 °C", "17 °C", "18 °C", "19 °C"]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SystemairConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the heating level."""
    async_add_entities([SystemairHeatingLevel(entry.runtime_data)])


class SystemairHeatingLevel(SystemairEntity, SelectEntity):
    """The heating level."""

    _attr_options = OPTIONS
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: SystemairCoordinator) -> None:
        """Initialize the heating level."""
        super().__init__(coordinator, "Heating level", "heating_level")

    @property
    def current_option(self) -> str | None:
        """Return the level, or None for the levels 6 to 29 that only the panel can set."""
        level = self.coordinator.data[REG_HC_TEMP_LVL]
        return OPTIONS[level] if level < len(OPTIONS) else None

    async def async_select_option(self, option: str) -> None:
        """Set the level."""
        await self.coordinator.async_write_register(REG_HC_TEMP_LVL, OPTIONS.index(option))
