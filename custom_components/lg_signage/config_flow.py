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
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import homeassistant.helpers.config_validation as cv

from .api import CMD_POWER, DEFAULT_PORT, LgSignageClient, LgSignageConnectionError, LgSignageError
from .const import (
    CONF_BROADCAST_ADDRESS,
    CONF_CAPABILITIES,
    CONF_FIRMWARE,
    CONF_IS_TV,
    CONF_LAST_CHANNEL,
    CONF_MODEL,
    CONF_SCAN_INTERVAL,
    CONF_SCAN_NOW,
    CONF_SERIAL,
    CONF_SET_ID,
    DEFAULT_BROADCAST_ADDRESS,
    DEFAULT_LAST_CHANNEL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_CHANNEL,
)
from .upnp import async_identify


class LgSignageConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a display by IP address. It must be switched on."""

    VERSION = 1

    _title: str
    _data: dict[str, Any]

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            client = LgSignageClient(host, user_input[CONF_PORT], user_input[CONF_SET_ID])
            try:
                # Also makes sure that something that speaks the protocol is there.
                # Commercial TVs answer in standby, but only this command.
                power = await client.command(CMD_POWER)
                info = await client.async_get_info() if power == "01" else {}
                if info.get("is_tv"):
                    info |= await async_identify(
                        async_get_clientsession(self.hass), host
                    )
            except LgSignageConnectionError:
                errors["base"] = "cannot_connect"
            except LgSignageError:
                errors["base"] = "not_lg_display"
            else:
                if power != "01":
                    errors["base"] = "display_off"
            if not errors:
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
                if info.get("is_tv"):
                    data[CONF_IS_TV] = True
                    self._title, self._data = title, data
                    return await self.async_step_scan()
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

    async def async_step_scan(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer to scan a TV, which cannot list its inputs and channels."""
        if user_input is not None:
            return self.async_create_entry(
                title=self._title, data={**self._data, **user_input}
            )
        return self.async_show_form(
            step_id="scan",
            data_schema=vol.Schema({vol.Required(CONF_SCAN_NOW, default=True): bool}),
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
                vol.Required(
                    CONF_LAST_CHANNEL,
                    default=options.get(CONF_LAST_CHANNEL, DEFAULT_LAST_CHANNEL),
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_CHANNEL)),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
