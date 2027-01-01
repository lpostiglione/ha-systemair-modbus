"""Config flow, options and diagnostics."""

import asyncio
import json
from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers.json import JSONEncoder
from pymodbus.client import AsyncModbusTcpClient
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.systemair.const import DOMAIN
from custom_components.systemair.diagnostics import async_get_config_entry_diagnostics

from .conftest import HOST, FakeUnit

BAD_HOST = "vent..local"


@pytest.fixture(autouse=True)
def bad_host():
    """Fail on the bad host name as Python does. The test package blocks the real lookup."""
    connect = AsyncModbusTcpClient.connect

    async def fake(self):
        if self.comm_params.host == BAD_HOST:
            BAD_HOST.encode("idna")
        return await connect(self)

    with patch.object(AsyncModbusTcpClient, "connect", fake):
        yield


async def submit(hass, **data):
    """Open the form for a new unit and submit it."""
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert flow["step_id"] == "user"
    return await hass.config_entries.flow.async_configure(flow["flow_id"], data)


async def test_new_unit(hass, unit):
    """The address is checked, stripped and stored."""
    result = await submit(hass, host=f" {HOST} ", port=unit.port)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"host": HOST, "port": unit.port, "unit_id": 1, "scan_interval": 10}
    await hass.async_block_till_done()
    assert result["result"].state is ConfigEntryState.LOADED


@pytest.mark.parametrize(
    ("fault", "error"),
    [
        ("off", "cannot_connect"),
        ("silent", "no_answer"),
        ("unit_id", "no_answer"),
        ("length", "no_answer"),
        ("host", "cannot_connect"),
    ],
)
async def test_wrong_address(hass, unit, fault, error):
    """What is wrong is named, the check closes its connection, and a second try works."""
    if fault == "off":
        await unit.stop()
    unit.silent = fault == "silent"
    unit.wrong_length = 201 if fault == "length" else None
    result = await submit(
        hass,
        host=BAD_HOST if fault == "host" else HOST,
        port=unit.port,
        unit_id=7 if fault == "unit_id" else 1,
    )
    assert result["errors"] == {"base": error}

    if fault == "off":
        await unit.start()
    unit.silent = False
    unit.wrong_length = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": HOST, "port": unit.port, "unit_id": 1}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    "data",
    [
        {"host": " "},
        {"port": 0},
        {"port": 502.9},
        {"unit_id": 0},
        {"unit_id": 256},
        {"unit_id": 1.9},
        {"scan_interval": 0},
    ],
)
async def test_values_out_of_range(hass, data):
    """Values that cannot work are refused by the form."""
    with pytest.raises(InvalidData):
        await submit(hass, **{"host": HOST, **data})


async def test_same_unit_twice(hass, loaded, unit):
    """The same unit is refused. Another one behind the same gateway is not a duplicate."""
    result = await submit(hass, host=HOST, port=unit.port)
    assert result["reason"] == "already_configured"
    result = await submit(hass, host=HOST, port=unit.port, unit_id=2)
    assert result["type"] is FlowResultType.FORM  # not aborted; there is no unit 2 here


async def test_new_address(hass, unit, loaded):
    """A moved unit keeps its entry, and with it the IDs of its entities."""
    flow = await loaded.start_reconfigure_flow(hass)
    other = FakeUnit()
    other.registers[214] = 201
    await other.start()
    try:
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"host": HOST, "port": other.port, "unit_id": 1}
        )
        assert result["reason"] == "reconfigure_successful"
        await hass.async_block_till_done()
        assert loaded.data == {
            "host": HOST, "port": other.port, "unit_id": 1, "scan_interval": 10
        }  # fmt: skip
        state = hass.states.get("sensor.systemair_ventilation_supply_air_temperature")
        assert state.state == "20.1"
    finally:
        await hass.config_entries.async_unload(loaded.entry_id)
        await other.stop()


async def test_two_forms_at_once(hass, unit):
    """Two forms submitted together make one entry."""

    async def check(*address):
        await asyncio.sleep(0.01)
        return {}

    data = {"host": HOST, "port": unit.port}
    with patch("custom_components.systemair.config_flow._async_check", check):
        results = await asyncio.gather(submit(hass, **data), submit(hass, **data))
    assert sorted(result["type"] for result in results) == ["abort", "create_entry"]
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


@pytest.mark.parametrize(
    ("wrong", "error"),
    [
        ({"port": 1}, "cannot_connect"),
        ({"host": BAD_HOST}, "cannot_connect"),
        ({"unit_id": 7}, "no_answer"),
    ],
)
async def test_new_address_is_checked(hass, unit, loaded, wrong, error):
    """A wrong address is not stored, and the entry goes on with the old one."""
    flow = await loaded.start_reconfigure_flow(hass)
    before = dict(loaded.data)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"host": HOST, "port": unit.port, "unit_id": 1, **wrong}
    )
    assert result["errors"] == {"base": error}
    await hass.async_block_till_done()
    assert loaded.data == before
    assert loaded.state is ConfigEntryState.LOADED

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"host": HOST, "port": unit.port, "unit_id": 1}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert loaded.state is ConfigEntryState.LOADED


async def test_new_address_taken_during_the_check(hass, unit, loaded):
    """Another entry got the address first: it is not stored twice, and the old one is used."""
    flow = await loaded.start_reconfigure_flow(hass)
    address = {"host": HOST, "port": 1, "unit_id": 1}

    async def check(*args):
        MockConfigEntry(domain=DOMAIN, data=address).add_to_hass(hass)
        return {}

    with patch("custom_components.systemair.config_flow._async_check", check):
        result = await hass.config_entries.flow.async_configure(flow["flow_id"], address)
    assert result["reason"] == "already_configured"
    await hass.async_block_till_done()
    assert loaded.data["port"] == unit.port
    assert loaded.state is ConfigEntryState.LOADED


async def test_new_address_while_busy(hass, unit, loaded):
    """An entry that cannot be unloaded keeps its address, and the user is told."""
    flow = await loaded.start_reconfigure_flow(hass)
    with patch("custom_components.systemair.async_unload_entry", return_value=False):
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"host": HOST, "port": 1, "unit_id": 1}
        )
    assert result["errors"] == {"base": "busy"}
    assert loaded.data["port"] == unit.port


async def test_options(hass, loaded):
    """A new scan interval is used at once."""
    flow = await hass.config_entries.options.async_init(loaded.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(flow["flow_id"], {"scan_interval": 1})
    await hass.config_entries.options.async_configure(flow["flow_id"], {"scan_interval": 30})
    await hass.async_block_till_done()
    assert loaded.runtime_data.update_interval.total_seconds() == 30


async def test_diagnostics(hass, unit, loaded):
    """The download says what went wrong, without the address, and also without a connection."""
    await unit.stop()
    await loaded.runtime_data.async_refresh()
    report = await async_get_config_entry_diagnostics(hass, loaded)
    assert report["last_poll_ok"] is False
    assert "Cannot connect" in report["last_error"]
    assert report["last_good_poll"]
    assert report["registers"][501] == 16
    assert HOST not in json.dumps(report, cls=JSONEncoder)

    await hass.config_entries.async_reload(loaded.entry_id)
    report = await async_get_config_entry_diagnostics(hass, loaded)
    assert report["state"] == "setup_retry"
    assert "Cannot connect" in report["reason"]
    assert HOST not in json.dumps(report, cls=JSONEncoder)
