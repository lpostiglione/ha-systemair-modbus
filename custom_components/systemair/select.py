"""The heating level of a Systemair unit."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import REG_HC_HEATER_TYPE, REG_HC_TEMP_LVL
from .coordinator import SystemairConfigEntry, SystemairCoordinator
from .entity import SystemairEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SystemairConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the heating level."""
    async_add_entities([SystemairHeatingLevel(entry.runtime_data)])


class SystemairHeatingLevel(SystemairEntity, SelectEntity):
    """The heating level."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: SystemairCoordinator) -> None:
        """Initialize the heating level."""
        super().__init__(coordinator, "Heating level", "heating_level")

    @property
    def options(self) -> list[str]:
        """Return the names of the levels, in their order. Automations use these texts.

        What a level means depends on the unit having a heater. Seen on a VSR150 without one
        and, by another project, on a VSR500 with one.
        """
        heater = self.coordinator.data[REG_HC_HEATER_TYPE] != 0
        temperatures = range(12, 23) if heater else range(15, 20)
        return ["Off", *(f"{temperature} °C" for temperature in temperatures)]

    @property
    def current_option(self) -> str | None:
        """Return the level, or None for a level that only the panel can set."""
        level = self.coordinator.data[REG_HC_TEMP_LVL]
        return self.options[level] if level < len(self.options) else None

    async def async_select_option(self, option: str) -> None:
        """Set the level. Ask the unit first, as its heater decides which level that is."""
        await self._async_ask_unit()
        if option not in self.options:
            raise HomeAssistantError(f"The ventilation unit has no heating level {option} any more")
        await self.coordinator.async_write_register(REG_HC_TEMP_LVL, self.options.index(option))
