"""Support for Systemair ventilation units over Modbus TCP."""

from __future__ import annotations

from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant

from .coordinator import SystemairConfigEntry, SystemairCoordinator

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.FAN,
    Platform.SELECT,
    Platform.SENSOR,
]


async def async_setup_entry(hass: HomeAssistant, entry: SystemairConfigEntry) -> bool:
    """Set up Systemair from a config entry."""
    coordinator = SystemairCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    async def _async_close(event: Event) -> None:
        await coordinator.async_shutdown()

    # Home Assistant does not unload entries when it stops. Without this the unit may still
    # hold the old connection when Home Assistant is back.
    entry.async_on_unload(hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, _async_close))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SystemairConfigEntry) -> bool:
    """Unload a config entry. The coordinator closes the connection."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
