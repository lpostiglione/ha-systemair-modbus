"""The fan of a Systemair unit."""

from __future__ import annotations

import math
from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util.percentage import percentage_to_ranged_value, ranged_value_to_percentage
from homeassistant.util.scaling import int_states_in_range

from .const import REG_FAN_ALLOW_MANUAL_FAN_STOP, REG_FAN_SPEED_LEVEL
from .coordinator import SystemairConfigEntry, SystemairCoordinator
from .entity import SystemairEntity

# Low, normal and high. 0 is off. 4 is auto, where the unit picks the speed.
SPEED_RANGE = (1, 3)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SystemairConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the fan."""
    async_add_entities([SystemairFan(entry.runtime_data)])


class SystemairFan(SystemairEntity, FanEntity):
    """The supply and extract fans, which the unit runs as one."""

    _attr_supported_features = (
        FanEntityFeature.SET_SPEED | FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
    )
    _attr_speed_count = int_states_in_range(SPEED_RANGE)

    def __init__(self, coordinator: SystemairCoordinator) -> None:
        """Initialize the fan."""
        super().__init__(coordinator, "Fan", "fan")

    @property
    def _level(self) -> int:
        return self.coordinator.data[REG_FAN_SPEED_LEVEL]

    @property
    def is_on(self) -> bool:
        """Return true if the fan runs. In auto it does without a percentage."""
        return self._level > 0

    @property
    def percentage(self) -> int | None:
        """Return the speed, or None in auto."""
        if self._level > SPEED_RANGE[1]:
            return None
        return ranged_value_to_percentage(SPEED_RANGE, self._level)

    async def _async_ask_unit(self) -> None:
        """Poll before a command that depends on the state: the panel can have changed it."""
        await self.coordinator.async_refresh()
        if not self.coordinator.last_update_success:
            raise HomeAssistantError("The ventilation unit does not answer")

    async def async_set_percentage(self, percentage: int) -> None:
        """Set the speed, rounded up to the next of the three levels."""
        if percentage == 0:
            await self.async_turn_off()
            return
        level = math.ceil(percentage_to_ranged_value(SPEED_RANGE, percentage))
        await self.coordinator.async_write_register(REG_FAN_SPEED_LEVEL, level)

    async def async_turn_on(
        self, percentage: int | None = None, preset_mode: str | None = None, **kwargs: Any
    ) -> None:
        """Turn on, at the lowest speed if none is given. A running fan keeps its speed."""
        if percentage is not None:
            await self.async_set_percentage(percentage)
            return
        await self._async_ask_unit()
        if not self.is_on:
            await self.coordinator.async_write_register(REG_FAN_SPEED_LEVEL, SPEED_RANGE[0])

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off, or to the lowest speed if the unit does not allow a manual stop."""
        await self._async_ask_unit()
        if self.coordinator.data[REG_FAN_ALLOW_MANUAL_FAN_STOP] == 1:
            await self.coordinator.async_write_register(REG_FAN_SPEED_LEVEL, 0)
        elif self.is_on:  # the lowest speed would start a fan that is off
            await self.coordinator.async_write_register(REG_FAN_SPEED_LEVEL, SPEED_RANGE[0])

    async def async_toggle(self, **kwargs: Any) -> None:
        """Turn on or off."""
        await self._async_ask_unit()
        await super().async_toggle(**kwargs)

    async def async_increase_speed(self, percentage_step: int | None = None) -> None:
        """Go faster. Auto has no speed to start from, so there it goes to high."""
        await self._async_ask_unit()
        if self.percentage is None:
            await self.async_set_percentage(100)
        else:
            await super().async_increase_speed(percentage_step)

    async def async_decrease_speed(self, percentage_step: int | None = None) -> None:
        """Go slower. Auto has no speed to start from, so there it goes to low."""
        await self._async_ask_unit()
        if self.percentage is None:
            await self.async_set_percentage(1)
        else:
            await super().async_decrease_speed(percentage_step)
