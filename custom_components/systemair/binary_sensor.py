"""The alarms and the heat recovery of a Systemair unit."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    ALARM_FILTER,
    REG_ALARMS_ALL,
    REG_ROTOR_RELAY_ACTIVE,
    REG_SYSTEM_TYPE,
    TYPES_WITHOUT_ROTOR,
)
from .coordinator import SystemairConfigEntry, SystemairCoordinator
from .entity import SystemairEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SystemairConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the alarms and the heat recovery."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            SystemairAlarm(coordinator, "Filter alarm", "filter_alarm", ALARM_FILTER),
            # Everything else, so that a filter that is due does not hide a fault. Also bits the
            # manual does not name: better an alarm to look up than one that nobody sees.
            SystemairAlarm(coordinator, "Alarm", "alarm", 0xFFFF & ~ALARM_FILTER),
        ]
    )
    if coordinator.data[REG_SYSTEM_TYPE] not in TYPES_WITHOUT_ROTOR:
        async_add_entities([SystemairHeatRecovery(coordinator)])


class SystemairHeatRecovery(SystemairEntity, BinarySensorEntity):
    """On while the rotor turns and takes the heat of the extract air to the supply air."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, coordinator: SystemairCoordinator) -> None:
        """Initialize the heat recovery."""
        super().__init__(coordinator, "Heat recovery", "heat_recovery")

    @property
    def is_on(self) -> bool:
        """Return true while the rotor is driven."""
        return self.coordinator.data[REG_ROTOR_RELAY_ACTIVE] == 1


class SystemairAlarm(SystemairEntity, BinarySensorEntity):
    """On while the unit reports one of the alarms in the mask."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self, coordinator: SystemairCoordinator, name: str, unique_suffix: str, mask: int
    ) -> None:
        """Initialize the alarm."""
        super().__init__(coordinator, name, unique_suffix)
        self._mask = mask

    @property
    def is_on(self) -> bool | None:
        """Return true on an alarm, or None if the unit does not tell."""
        alarms = self.coordinator.data.get(REG_ALARMS_ALL)
        return None if alarms is None else bool(alarms & self._mask)
