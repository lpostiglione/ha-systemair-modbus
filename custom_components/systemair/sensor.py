"""The sensors of a Systemair unit."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import (
    MAX_LENGTH_STATE_STATE,
    PERCENTAGE,
    REVOLUTIONS_PER_MINUTE,
    EntityCategory,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    ALARM_NAMES,
    ALARM_PROBES,
    PROBE_NAMES,
    REG_ALARMS_ALL,
    REG_DAMPER_PWM,
    REG_FAN_EF_PWM,
    REG_FAN_EF_RPM,
    REG_FAN_SF_PWM,
    REG_FAN_SF_RPM,
    REG_FILTER_DAYS,
    REG_FILTER_PER,
    REG_HC_COOLER_TYPE,
    REG_HC_HEATER_TYPE,
    REG_HC_PREHEATER_TYPE,
    REG_HC_TEMP_IN1,
    REG_HC_TEMP_IN2,
    REG_HC_TEMP_IN3,
    REG_HC_TEMP_IN4,
    REG_HC_TEMP_IN5,
    REG_HC_TEMP_SP,
    REG_HC_TEMP_STATE,
    REG_HC_WC_SIGNAL,
    REG_HC_WH_SIGNAL,
    REG_RH_SENSOR_DATA_VALID,
    REG_RH_SENSOR_PRESENT,
    REG_RH_SENSOR_VALUE,
    REG_ROTOR_STATE,
    REG_SYSTEM_BOOT_PROG_V_HIGH,
    REG_SYSTEM_PROG_STATE,
    REG_SYSTEM_PROG_V_HIGH,
    REG_SYSTEM_TYPE,
    ROTOR_STATE_MAP,
    SYSTEM_TYPE_MAP,
)
from .coordinator import SystemairConfigEntry, SystemairCoordinator
from .entity import SystemairEntity, version

PROGRAM_STATE_MAP = {1: "Main program", 2: "Boot loader", 3: "Boot loading"}


@dataclass(frozen=True)
class SensorDesc:
    """A sensor that shows one register."""

    name: str
    reg: int
    unit: str
    device_class: SensorDeviceClass | None = None
    state_class: SensorStateClass | None = SensorStateClass.MEASUREMENT
    exists: Callable[[dict[int, int]], bool] = lambda data: True
    valid: Callable[[dict[int, int]], bool] = lambda data: True


@dataclass(frozen=True)
class TemperatureDesc(SensorDesc):
    """A temperature: a signed number of tenths of a degree."""

    unit: str = UnitOfTemperature.CELSIUS
    device_class: SensorDeviceClass | None = SensorDeviceClass.TEMPERATURE


SENSORS = (
    # A setting, so no statistics
    TemperatureDesc("Heating target", REG_HC_TEMP_SP, state_class=None),
    TemperatureDesc("Supply air temperature", REG_HC_TEMP_IN1),
    TemperatureDesc("Extract air temperature", REG_HC_TEMP_IN2),
    TemperatureDesc("Overheat/Frost temperature", REG_HC_TEMP_IN4),
    TemperatureDesc("Outdoor air temperature", REG_HC_TEMP_IN5),
    TemperatureDesc(
        "Exhaust/Preheater temperature",
        REG_HC_TEMP_IN3,
        exists=lambda data: data[REG_HC_PREHEATER_TYPE] != 0,
    ),
    SensorDesc("Supply fan PWM", REG_FAN_SF_PWM, PERCENTAGE),
    SensorDesc("Extract fan PWM", REG_FAN_EF_PWM, PERCENTAGE),
    SensorDesc("Supply fan RPM", REG_FAN_SF_RPM, REVOLUTIONS_PER_MINUTE),
    SensorDesc("Extract fan RPM", REG_FAN_EF_RPM, REVOLUTIONS_PER_MINUTE),
    SensorDesc("Damper position", REG_DAMPER_PWM, PERCENTAGE),
    SensorDesc("Filter period", REG_FILTER_PER, "months", state_class=None),
    SensorDesc("Filter days since change", REG_FILTER_DAYS, "days", state_class=None),
    SensorDesc(
        "Relative humidity",
        REG_RH_SENSOR_VALUE,
        PERCENTAGE,
        SensorDeviceClass.HUMIDITY,
        exists=lambda data: data.get(REG_RH_SENSOR_PRESENT) == 1,  # not read on 4.x
        valid=lambda data: data.get(REG_RH_SENSOR_DATA_VALID) == 1,
    ),
    # The analog output drives a water heater only
    SensorDesc(
        "Heater output",
        REG_HC_WH_SIGNAL,
        PERCENTAGE,
        exists=lambda data: data[REG_HC_HEATER_TYPE] == 1,
    ),
    SensorDesc(
        "Cooler output",
        REG_HC_WC_SIGNAL,
        PERCENTAGE,
        exists=lambda data: data[REG_HC_COOLER_TYPE] != 0,
    ),
)


@dataclass(frozen=True)
class DiagnosticDesc:
    """A diagnostic sensor, disabled by default."""

    name: str
    unique_suffix: str
    value: Callable[[dict[int, int]], str | int | None]


DIAGNOSTICS = (
    DiagnosticDesc(
        "Model", "systemair_model", lambda data: SYSTEM_TYPE_MAP.get(data[REG_SYSTEM_TYPE])
    ),
    DiagnosticDesc("System type", "diag_501", lambda data: data[REG_SYSTEM_TYPE]),
    DiagnosticDesc(
        "Firmware version",
        "systemair_firmware_version",
        lambda data: version(data, REG_SYSTEM_PROG_V_HIGH),
    ),
    DiagnosticDesc(
        "Bootloader version",
        "systemair_bootloader_version",
        lambda data: version(data, REG_SYSTEM_BOOT_PROG_V_HIGH),
    ),
    DiagnosticDesc(
        "Program state",
        "systemair_program_state",
        lambda data: PROGRAM_STATE_MAP.get(data[REG_SYSTEM_PROG_STATE]),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SystemairConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors this unit has."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(
                SystemairRegisterSensor(coordinator, desc)
                for desc in SENSORS
                if desc.exists(coordinator.data)
            ),
            SystemairRotorState(coordinator),
            SystemairActiveAlarms(coordinator),
            *(SystemairDiagnosticSensor(coordinator, desc) for desc in DIAGNOSTICS),
        ]
    )


class SystemairRegisterSensor(SystemairEntity, SensorEntity):
    """A sensor that shows one register."""

    def __init__(self, coordinator: SystemairCoordinator, desc: SensorDesc) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, desc.name, str(desc.reg))
        self._desc = desc
        self._attr_native_unit_of_measurement = desc.unit
        self._attr_device_class = desc.device_class
        self._attr_state_class = desc.state_class

    @property
    def native_value(self) -> float | None:
        """Return the value of the register."""
        data = self.coordinator.data
        if not self._desc.valid(data):
            return None
        raw = data[self._desc.reg]
        if not isinstance(self._desc, TemperatureDesc):
            return raw
        probe = self._desc.reg - REG_HC_TEMP_IN1  # negative for the heating target
        if probe >= 0 and data[REG_HC_TEMP_STATE] >> probe & 1:
            return None  # the unit reports a fault of this probe
        if raw >= 0x8000:
            raw -= 0x10000
        # A probe that is missing or broken reads about -40.4
        return raw / 10 if raw > -400 else None


class SystemairRotorState(SystemairEntity, SensorEntity):
    """What the heat exchanger's rotor is doing, in words."""

    def __init__(self, coordinator: SystemairCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "Rotor state", "rotor_state")

    @property
    def native_value(self) -> str:
        """Return the state."""
        return ROTOR_STATE_MAP.get(self.coordinator.data[REG_ROTOR_STATE], "Unknown")


class SystemairActiveAlarms(SystemairEntity, SensorEntity):
    """The names of the alarms the unit reports."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SystemairCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "Active alarms", "active_alarms")

    @property
    def native_value(self) -> str | None:
        """Return the names, or None if the unit does not tell."""
        data = self.coordinator.data
        if (alarms := data.get(REG_ALARMS_ALL)) is None:
            return None
        names = []
        for bit in range(16):
            if not alarms >> bit & 1:
                continue
            name = ALARM_NAMES.get(bit, f"Unknown ({bit})")
            faults = data[REG_HC_TEMP_STATE]
            probes = [probe for i, probe in enumerate(PROBE_NAMES) if faults >> i & 1]
            if 1 << bit == ALARM_PROBES and probes:
                name += f" ({', '.join(probes)})"
            names.append(name)
        # With almost every alarm on, cut: a longer state would be refused and show as unknown
        return ", ".join(names)[:MAX_LENGTH_STATE_STATE] or "None"


class SystemairDiagnosticSensor(SystemairEntity, SensorEntity):
    """A diagnostic sensor."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: SystemairCoordinator, desc: DiagnosticDesc) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, desc.name, desc.unique_suffix)
        self._desc = desc

    @property
    def native_value(self) -> str | int | None:
        """Return the value."""
        return self._desc.value(self.coordinator.data)
