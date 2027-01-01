"""The fan of a Systemair unit."""

from __future__ import annotations

import math
from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.core import HomeAssistant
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
        elif not self.is_on:
            await self.coordinator.async_write_register(REG_FAN_SPEED_LEVEL, SPEED_RANGE[0])

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off, or to the lowest speed if the unit does not allow a manual stop."""
        if not self.is_on:
            return  # the lowest speed would start it
        allowed = self.coordinator.data[REG_FAN_ALLOW_MANUAL_FAN_STOP] == 1
        await self.coordinator.async_write_register(
            REG_FAN_SPEED_LEVEL, 0 if allowed else SPEED_RANGE[0]
        )
