"""The connection to the unit: one poll of all registers, and writes."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import timedelta
import logging

from pymodbus.client import AsyncModbusTcpClient
from pymodbus.exceptions import ModbusException, ModbusIOException

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import TimestampDataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_UNIT_ID,
    DEFAULT_SCAN_INTERVAL,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    REG_ALARMS_ALL,
    REG_SYSTEM_PROG_V_HIGH,
)

_LOGGER = logging.getLogger(__name__)

TIMEOUT = 5  # seconds, for connecting and for each answer

# Modbus function codes
READ_HOLDING_REGISTERS = 3
READ_REFUSED = READ_HOLDING_REGISTERS | 0x80
NO_SUCH_REGISTER = 2  # the reason given with a refusal
WRITE_REGISTER = 6

# What one poll reads: first register, numbered from 1 as in the manual, and count
BLOCKS = (
    (501, 8),  # model and versions, which decide what else there is
    (101, 14),  # fan level, outputs, speeds, manual stop allowed
    (201, 20),  # heater, cooler, heating level, temperatures
    (301, 2),  # damper
    (351, 2),  # rotor
    (381, 4),  # humidity sensor
    (601, 2),  # filter
    (651, 6),  # humidity sensor present
    (REG_ALARMS_ALL, 1),
)
# Blocks of which firmware 4.x has nothing. It would return zeros, as it does for 508.
SINCE_FIRMWARE_5 = (381, 651)
# A unit that has no such register still works, without the entities' values
OPTIONAL = (REG_ALARMS_ALL,)

type SystemairConfigEntry = ConfigEntry[SystemairCoordinator]


def create_client(host: str, port: int) -> AsyncModbusTcpClient:
    """Create a client that leaves reconnecting to its owner.

    The unit seems to serve one connection at a time. A client that reconnects by itself
    outlives its owner and then takes the unit away from the next client.
    """
    return AsyncModbusTcpClient(host, port=port, timeout=TIMEOUT, retries=0, reconnect_delay=0)


async def async_read_unit(client: AsyncModbusTcpClient, unit: int) -> dict[int, int]:
    """Read all registers the integration uses, or raise a ModbusException."""
    data: dict[int, int] = {}
    for first, count in BLOCKS:
        if first in SINCE_FIRMWARE_5 and data[REG_SYSTEM_PROG_V_HIGH] < 5:
            continue
        response = await client.read_holding_registers(
            address=first - 1, count=count, device_id=unit
        )
        if (
            first in OPTIONAL
            and response.function_code == READ_REFUSED
            and response.exception_code == NO_SUCH_REGISTER
        ):
            continue
        # A refusal has another function code
        if response.function_code != READ_HOLDING_REGISTERS or len(response.registers) != count:
            raise ModbusIOException(f"No registers from {first} on: {response}")
        data.update(enumerate(response.registers, first))
    return data


class SystemairCoordinator(TimestampDataUpdateCoordinator[dict[int, int]]):
    """Polls the unit. The data is the raw value of each register, by its number."""

    config_entry: SystemairConfigEntry

    def __init__(self, hass: HomeAssistant, entry: SystemairConfigEntry) -> None:
        """Initialize the coordinator."""
        interval = entry.options.get(
            CONF_SCAN_INTERVAL, entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="systemair coordinator",
            # Before version 0.5 any number could be stored, 0 and negative ones too
            update_interval=timedelta(
                seconds=min(MAX_SCAN_INTERVAL, max(MIN_SCAN_INTERVAL, interval))
            ),
        )
        self._host: str = entry.data[CONF_HOST]
        self._port: int = entry.data[CONF_PORT]
        self._unit: int = entry.data[CONF_UNIT_ID]
        self._client: AsyncModbusTcpClient | None = None
        self._lock = asyncio.Lock()

    def _close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    async def async_shutdown(self) -> None:
        """Close the connection, on unload, after a failed setup and when Home Assistant stops."""
        await super().async_shutdown()
        async with self._lock:
            self._close()

    async def _async_run[T](self, request: Callable[[AsyncModbusTcpClient], Awaitable[T]]) -> T:
        """Run a request on the open connection, and once on a new one if that has gone bad."""
        async with self._lock:
            while True:
                if self._shutdown_requested:
                    raise ConnectionError("The integration is unloaded")
                reused = self._client is not None and self._client.connected
                try:
                    if not reused:
                        self._close()
                        self._client = create_client(self._host, self._port)
                        if not await self._client.connect():
                            raise ConnectionError(f"Cannot connect to {self._host}:{self._port}")
                    return await request(self._client)
                except (ConnectionError, ModbusException) as err:
                    self._close()
                    # pymodbus 3.13 turns a cancelled request into a ModbusException
                    if asyncio.current_task().cancelling():
                        raise asyncio.CancelledError from err
                    if not reused:
                        raise
                except asyncio.CancelledError:
                    self._close()  # its answer may still come
                    raise

    async def _async_update_data(self) -> dict[int, int]:
        try:
            return await self._async_run(lambda client: async_read_unit(client, self._unit))
        except (ConnectionError, ModbusException) as err:
            raise UpdateFailed(f"Modbus error: {err}") from err

    async def async_write_register(self, register: int, value: int) -> None:
        """Write one register and show the new value at once."""
        try:
            # Values are absolute, so a repeat on a new connection does no harm
            response = await self._async_run(
                lambda client: client.write_register(
                    address=register - 1, value=value, device_id=self._unit
                )
            )
        except (ConnectionError, ModbusException) as err:
            raise HomeAssistantError(f"Could not write to the ventilation unit: {err}") from err
        # The unit confirms a write by repeating it. A refusal has another function code.
        if response.function_code != WRITE_REGISTER or (
            (response.address, response.registers) != (register - 1, [value])
        ):
            raise HomeAssistantError(f"The ventilation unit refused the change: {response}")
        self.async_set_updated_data({**self.data, register: value})
        await self.async_request_refresh()  # the values that follow, such as the fan speeds
