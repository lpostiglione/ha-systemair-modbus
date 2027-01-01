"""The connection: it comes back by itself, and there is never more than one."""

import asyncio
from datetime import timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import async_fire_time_changed

FAN = "fan.systemair_ventilation_fan"
SUPPLY = "sensor.systemair_ventilation_supply_air_temperature"


async def pass_time(hass, seconds):
    """Let the time pass that a scheduled poll or setup retry waits for."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done(wait_background_tasks=True)


async def settle(unit, connections):
    """Wait until the unit has seen connections close."""
    for _ in range(50):
        if len(unit.open) == connections:
            return
        await asyncio.sleep(0.01)
    assert len(unit.open) == connections


@pytest.mark.parametrize("fault", ["off", "silent"])
async def test_unit_not_ready_at_start(hass, unit, entry, fault):
    """Setup is tried again, and a failed attempt leaves no connection behind."""
    if fault == "off":
        await unit.stop()
    unit.silent = True
    await hass.config_entries.async_setup(entry.entry_id)
    for _ in range(3):
        await hass.config_entries.async_reload(entry.entry_id)
        assert entry.state is ConfigEntryState.SETUP_RETRY
        await settle(unit, 0)

    if fault == "off":
        await unit.start()
    unit.silent = False
    await pass_time(hass, 700)

    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(SUPPLY).state == "19.0"
    await settle(unit, 1)


@pytest.mark.parametrize("fault", ["off", "silent"])
async def test_outage_while_running(hass, unit, loaded, fault):
    """Entities go unavailable and come back with the next poll."""
    if fault == "off":
        await unit.stop()
    unit.silent = True
    await pass_time(hass, 11)
    assert hass.states.get(SUPPLY).state == "unavailable"
    await settle(unit, 0)

    if fault == "off":
        await unit.start()
    unit.silent = False
    accepted = unit.accepted
    await asyncio.sleep(0.5)
    # Only a poll connects. pymodbus reconnecting by itself is what left connections behind.
    assert unit.accepted == accepted

    unit.registers[214] = 201
    await pass_time(hass, 22)
    assert hass.states.get(SUPPLY).state == "20.1"
    assert unit.accepted == accepted + 1
    await settle(unit, 1)


async def test_connection_dropped_in_a_poll(hass, unit, loaded):
    """The poll is done again on a new connection, and nobody notices."""
    changes = []
    hass.bus.async_listen("state_changed", lambda event: changes.append(event.data["new_state"]))
    unit.drop_after = 3
    unit.registers[214] = 201
    await pass_time(hass, 11)

    assert unit.accepted == 2
    assert hass.states.get(SUPPLY).state == "20.1"
    assert not [state for state in changes if state.state == "unavailable"]


async def test_one_connection_is_kept_and_closed(hass, unit, loaded):
    """Polls share a connection, reload replaces it, unload closes it."""
    for i in range(1, 4):
        unit.registers[214] = 200 + i
        await pass_time(hass, 11 * i)
        assert hass.states.get(SUPPLY).state == f"20.{i}"
    assert unit.accepted == 1

    assert await hass.config_entries.async_reload(loaded.entry_id)
    await settle(unit, 1)
    assert unit.accepted == 2

    assert await hass.config_entries.async_unload(loaded.entry_id)
    await settle(unit, 0)


async def test_closed_when_home_assistant_stops(hass, unit, loaded):
    """The unit is free for the next start."""
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    await settle(unit, 0)


async def test_cancelled_poll_does_not_connect_again(hass, unit, loaded):
    """A cancelled poll ends, instead of being taken for a bad connection."""
    unit.silent = True
    poll = hass.async_create_task(loaded.runtime_data.async_refresh())
    await asyncio.sleep(0.05)
    poll.cancel()
    with pytest.raises(asyncio.CancelledError):
        await poll
    assert unit.accepted == 1
    await settle(unit, 0)


@pytest.mark.parametrize(("fault", "value"), [("wrong_length", 201), ("read_function", 4)])
async def test_answer_to_something_else(hass, unit, loaded, fault, value):
    """An answer that does not fit the request counts as a bad connection."""
    setattr(unit, fault, value)
    await pass_time(hass, 11)
    assert hass.states.get(SUPPLY).state == "unavailable"
    await settle(unit, 0)


@pytest.mark.parametrize(("stored", "used"), [(0, 5), (-5, 5), (86400, 3600)])
async def test_stored_scan_interval_without_limits(hass, unit, entry, stored, used):
    """Earlier versions accepted any number: 0 never polled, a negative one without a pause."""
    hass.config_entries.async_update_entry(entry, options={"scan_interval": stored})
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data.update_interval == timedelta(seconds=used)
