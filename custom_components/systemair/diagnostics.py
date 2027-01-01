"""Diagnostics for a Systemair unit."""

from __future__ import annotations

from typing import Any

import pymodbus

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .const import CONF_HOST
from .coordinator import SystemairConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SystemairConfigEntry
) -> dict[str, Any]:
    """Return the settings, what went wrong last and the registers last read."""

    def without_host(text: object) -> str | None:
        return str(text).replace(entry.data[CONF_HOST], REDACTED) if text else None

    report: dict[str, Any] = {
        "state": entry.state.value,
        "reason": without_host(entry.reason),
        "pymodbus": pymodbus.__version__,
        "data": async_redact_data(dict(entry.data), {CONF_HOST}),
        "options": dict(entry.options),
    }
    if entry.state is ConfigEntryState.LOADED:  # else there is no coordinator to ask
        coordinator = entry.runtime_data
        report |= {
            "last_poll_ok": coordinator.last_update_success,
            "last_good_poll": coordinator.last_update_success_time,
            "last_error": without_host(coordinator.last_exception),
            "registers": coordinator.data,
        }
    return report
