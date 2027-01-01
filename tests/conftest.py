"""A fake unit on localhost, and the integration set up against it."""

import asyncio
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.systemair.const import DOMAIN

HOST = "127.0.0.1"
ENTRY_ID = "01JTESTENTRY0000000000TEST"

# What a VSR150 with firmware 4.5.0 answered. What it has no register for, it returns as 0.
REGISTERS = {
    101: [1, 21, 22, 35, 38, 44, 46, 1, 42, 42, 4380, 4020, 1, 1],
    201: [0, 0, 0, 0, 0, 70, 0, 0, 0, 150, 160, 170, 180, 190, 225, 0xFE6C, 188, 130, 0, 0],
    351: [4, 0],
    501: [16, 4, 5, 0, 2, 0, 2, 0],
    601: [12, 500],
    651: [0, 0, 1, 3, 0, 0],
    801: [0],
}


class FakeUnit:
    """A Modbus TCP server that, like the unit seems to, serves one connection at a time.

    A later connection is accepted, but gets no answer while an earlier one is open.
    """

    def __init__(self) -> None:
        """Initialize the unit, switched off."""
        self.registers = {
            first + i: value
            for first, values in REGISTERS.items()
            for i, value in enumerate(values)
        }
        self.silent = False
        self.refuse_writes = False
        self.confirm_wrongly = False
        self.read_function = 3
        self.wrong_length: int | None = None  # the first register of a block
        self.refuse_read: int | None = None  # the first register of a block
        self.refusal = bytes([0x83, 2])  # no such register
        self.drop_after: int | None = None  # close the connection after this many answers
        self.accepted = 0
        self.writes: list[tuple[int, int]] = []
        self.reads: list[tuple[int, int]] = []  # first register and count
        self.open: list[asyncio.StreamWriter] = []
        self.port: int | None = None
        self._server: asyncio.Server | None = None

    async def start(self) -> None:
        """Switch on, at the same port as before."""
        self._server = await asyncio.start_server(self._serve, HOST, self.port or 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        """Switch off: drop the connections and refuse new ones."""
        self._server.close()
        for writer in list(self.open):
            writer.transport.abort()
        await asyncio.sleep(0.01)

    def _answer(self, unit: int, pdu: bytes) -> bytes | None:
        number = int.from_bytes(pdu[1:3]) + 1
        value = int.from_bytes(pdu[3:5])
        if self.silent or unit != 1:
            return None
        if pdu[0] == 3 and number == self.refuse_read:
            return self.refusal
        if pdu[0] == 3:
            self.reads.append((number, value))
            if number == self.wrong_length:
                value += 1
            values = [self.registers.get(number + i, 0) for i in range(value)]
            return bytes([self.read_function, 2 * value]) + b"".join(v.to_bytes(2) for v in values)
        if self.refuse_writes:
            return bytes([pdu[0] | 0x80, 4])
        if self.confirm_wrongly:
            return pdu[:3] + (value + 1).to_bytes(2)
        self.writes.append((number, value))
        self.registers[number] = value
        return pdu

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.accepted += 1
        self.open.append(writer)
        try:
            while True:
                head = await reader.readexactly(7)
                pdu = await reader.readexactly(int.from_bytes(head[4:6]) - 1)
                answer = self._answer(head[6], pdu)
                if answer is None or self.open[0] is not writer:
                    continue
                if self.drop_after is not None:
                    self.drop_after -= 1
                    if self.drop_after < 0:
                        self.drop_after = None
                        return
                writer.write(head[:4] + (len(answer) + 1).to_bytes(2) + head[6:7] + answer)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.open.remove(writer)
            writer.close()


@pytest.fixture(autouse=True)
def integration(enable_custom_integrations, socket_enabled):
    """Load the integration from this repository, with short timeouts."""
    with patch("custom_components.systemair.coordinator.TIMEOUT", 0.2):
        yield


@pytest.fixture
async def unit():
    """A unit that is switched on."""
    unit = FakeUnit()
    await unit.start()
    yield unit
    await unit.stop()


@pytest.fixture
def entry(hass, unit) -> MockConfigEntry:
    """An entry as version 0.4 stored it."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id=ENTRY_ID,
        title="Systemair Ventilation",
        unique_id=f"systemair_{HOST}",
        data={"host": HOST, "port": unit.port, "unit_id": 1, "scan_interval": 10},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def loaded(hass, entry) -> MockConfigEntry:
    """The entry, set up."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
