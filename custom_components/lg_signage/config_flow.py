"""Config flow for LG signage displays."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_MAC, CONF_NAME, CONF_PORT
from homeassistant.core import callback
import homeassistant.helpers.config_validation as cv

from .api import DEFAULT_PORT, LgSignageClient, LgSignageConnectionError, LgSignageError
from .const import (
    CONF_BROADCAST_ADDRESS,
    CONF_CAPABILITIES,
    CONF_FIRMWARE,
    CONF_MODEL,
    CONF_SCAN_INTERVAL,
    CONF_SERIAL,
    CONF_SET_ID,
    DEFAULT_BROADCAST_ADDRESS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)


class LgSignageConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a display by IP address. It must be switched on."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            client = LgSignageClient(host, user_input[CONF_PORT], user_input[CONF_SET_ID])
            try:
                info = await client.async_get_info()
                if not (info.get("model") or info.get("serial")):
                    # Not every model answers the identity commands; make sure
                    # something that speaks the protocol is there.
                    await client.command("ka")
            except LgSignageConnectionError:
                errors["base"] = "cannot_connect"
            except LgSignageError:
                errors["base"] = "not_lg_display"
            else:
                await self.async_set_unique_id(
                    info.get("mac") or info.get("serial") or host
                )
                self._abort_if_unique_id_configured()
                title = user_input.get(CONF_NAME) or info.get("model") or f"LG {host}"
                data = {
                    CONF_HOST: host,
                    CONF_PORT: user_input[CONF_PORT],
                    CONF_SET_ID: user_input[CONF_SET_ID],
                    CONF_CAPABILITIES: info.get("capabilities", {}),
                }
                for key, conf in (
                    ("mac", CONF_MAC),
                    ("model", CONF_MODEL),
                    ("serial", CONF_SERIAL),
                    ("firmware", CONF_FIRMWARE),
                ):
                    if info.get(key):
                        data[conf] = info[key]
                return self.async_create_entry(title=title, data=data)

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): cv.port,
                vol.Required(CONF_SET_ID, default=1): vol.All(
                    vol.Coerce(int), vol.Range(min=0, max=255)
                ),
                vol.Optional(CONF_NAME): str,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return LgSignageOptionsFlow()


class LgSignageOptionsFlow(OptionsFlow):
    """Polling interval and Wake-on-LAN broadcast address."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=300)),
                vol.Required(
                    CONF_BROADCAST_ADDRESS,
                    default=options.get(
                        CONF_BROADCAST_ADDRESS, DEFAULT_BROADCAST_ADDRESS
                    ),
                ): str,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
