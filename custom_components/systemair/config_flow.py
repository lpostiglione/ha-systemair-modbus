"""Config flow for Systemair."""

from __future__ import annotations

from typing import Any

from pymodbus.exceptions import ModbusException
import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback

from .const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_UNIT_ID,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_UNIT_ID,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .coordinator import async_read_unit, create_client

# Whole numbers only: coercing would turn unit 1.9 into another unit
SCAN_INTERVAL = vol.All(int, vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL))

ADDRESS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): vol.All(str, vol.Strip, vol.Length(min=1)),
        vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(int, vol.Range(min=1, max=65535)),
        vol.Required(CONF_UNIT_ID, default=DEFAULT_UNIT_ID): vol.All(
            int,
            vol.Range(min=1, max=255),  # 0 is a broadcast, which any unit may answer
        ),
    }
)
USER_SCHEMA = ADDRESS_SCHEMA.extend(
    {vol.Required(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): SCAN_INTERVAL}
)


async def _async_check(host: str, port: int, unit: int) -> dict[str, str]:
    """Read the unit as a poll does, and return the error to show if that fails."""
    client = create_client(host, port)
    try:
        if not await client.connect():
            return {"base": "cannot_connect"}
        await async_read_unit(client, unit)
    except ValueError:  # not a host name, such as "a..b"
        return {"base": "cannot_connect"}
    except ModbusException:
        return {"base": "no_answer"}
    finally:
        client.close()
    return {}


class SystemairConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Systemair."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SystemairOptionsFlowHandler:
        """Create the options flow."""
        return SystemairOptionsFlowHandler()

    def _abort_if_configured(self, user_input: dict[str, Any]) -> None:
        """Abort if another entry has this unit. Several units can share a gateway."""
        self._async_abort_entries_match(
            {key: user_input[key] for key in (CONF_HOST, CONF_PORT, CONF_UNIT_ID)}
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the address of a new unit."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._abort_if_configured(user_input)
            errors = await _async_check(
                user_input[CONF_HOST], user_input[CONF_PORT], user_input[CONF_UNIT_ID]
            )
            self._abort_if_configured(user_input)  # by another flow, during the check
            if not errors:
                return self.async_create_entry(title=DEFAULT_NAME, data=user_input)

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def _async_check_instead_of(
        self, entry: ConfigEntry, user_input: dict[str, Any]
    ) -> dict[str, str]:
        """Check an address with the entry unloaded, and load the entry again if it is no good.

        At the same address the entry's own connection may be the only one the unit serves.
        """
        if not entry.state.recoverable or not await self.hass.config_entries.async_unload(
            entry.entry_id
        ):
            return {"base": "busy"}
        good = False
        try:
            errors = await _async_check(
                user_input[CONF_HOST], user_input[CONF_PORT], user_input[CONF_UNIT_ID]
            )
            self._abort_if_configured(user_input)  # by another flow, during the check
            good = not errors
        finally:
            if not good:
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return errors

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new address. The entities stay, as their IDs come from the entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            self._abort_if_configured(user_input)
            errors = await self._async_check_instead_of(entry, user_input)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=None,  # was made from the host before version 0.5
                    data_updates=user_input,
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                ADDRESS_SCHEMA, user_input or entry.data
            ),
            errors=errors,
        )


class SystemairOptionsFlowHandler(OptionsFlowWithReload):
    """Handle the options."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the scan interval."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_SCAN_INTERVAL): SCAN_INTERVAL}),
                {
                    CONF_SCAN_INTERVAL: self.config_entry.options.get(
                        CONF_SCAN_INTERVAL,
                        self.config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    )
                },
            ),
        )
