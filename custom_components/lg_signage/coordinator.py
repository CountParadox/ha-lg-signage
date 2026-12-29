"""Data update coordinator for LG signage displays."""

from __future__ import annotations

from datetime import timedelta
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_MAC
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import (
    CMD_ASPECT,
    CMD_BACKLIGHT,
    CMD_BRIGHTNESS,
    CMD_COLOR,
    CMD_CONTRAST,
    CMD_ENERGY_SAVING,
    CMD_INPUT,
    CMD_MUTE,
    CMD_OSD,
    CMD_PICTURE_MODE,
    CMD_POWER,
    CMD_REMOTE_LOCK,
    CMD_SCREEN_OFF,
    CMD_SHARPNESS,
    CMD_SOUND_MODE,
    CMD_TEMPERATURE,
    CMD_TUNE,
    CMD_VOLUME,
    CMD_WAKE_ON_LAN,
    READ,
    LgSignageClient,
    LgSignageCommandError,
    LgSignageConnectionError,
    LgSignageError,
    send_wake_on_lan,
    tune_data,
)
from .const import (
    CONF_BROADCAST_ADDRESS,
    CONF_CAPABILITIES,
    CONF_SCAN_INTERVAL,
    DEFAULT_BROADCAST_ADDRESS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    WAKE_RETRY_SECONDS,
    WAKE_TIMEOUT_SECONDS,
)

_LOGGER = logging.getLogger(__name__)

type LgSignageConfigEntry = ConfigEntry[LgSignageCoordinator]

KEY_POWER = "power"

# Polled when the display lists them in its capabilities.
OPTIONAL_COMMANDS = (
    CMD_INPUT,
    CMD_VOLUME,
    CMD_MUTE,
    CMD_SCREEN_OFF,
    CMD_BACKLIGHT,
    CMD_BRIGHTNESS,
    CMD_CONTRAST,
    CMD_COLOR,
    CMD_SHARPNESS,
    CMD_PICTURE_MODE,
    CMD_SOUND_MODE,
    CMD_ENERGY_SAVING,
    CMD_ASPECT,
    CMD_REMOTE_LOCK,
    CMD_OSD,
    CMD_WAKE_ON_LAN,
)
# Polled always; not part of the capability list.
ALWAYS_COMMANDS = (CMD_TEMPERATURE,)


class LgSignageCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll one display.

    These displays drop off the network when switched off, so a refused
    connection means "off" rather than an error.
    """

    config_entry: LgSignageConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: LgSignageConfigEntry, client: LgSignageClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {client.host}",
            update_interval=timedelta(
                seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self.client = client
        self.capabilities: dict[str, str] = dict(entry.data.get(CONF_CAPABILITIES, {}))
        self._wake_deadline = 0.0
        self._cancel_wake: Any = None

    def supports(self, command: str) -> bool:
        """True if the display lists the command (or sent no list at all)."""
        return not self.capabilities or command in self.capabilities

    @property
    def polled_commands(self) -> list[str]:
        commands = [c for c in OPTIONAL_COMMANDS if self.supports(c)]
        return [CMD_POWER, *commands, *ALWAYS_COMMANDS]

    async def _async_update_data(self) -> dict[str, Any]:
        commands = self.polled_commands
        try:
            replies = await self.client.batch([(c, READ) for c in commands])
        except LgSignageConnectionError:
            return {KEY_POWER: False}
        data: dict[str, Any] = dict(zip(commands, replies, strict=True))
        data[KEY_POWER] = data.get(CMD_POWER) == "01"
        return data

    @property
    def is_on(self) -> bool:
        return bool(self.data) and bool(self.data.get(KEY_POWER))

    def value(self, command: str) -> int | None:
        """Current value of a command as an integer, if known."""
        raw = (self.data or {}).get(command)
        if raw is None or not self.is_on:
            return None
        try:
            return int(raw, 16)
        except ValueError:
            return None

    async def async_set(self, command: str, value: int) -> None:
        """Set a one-byte value and update the state from the reply."""
        try:
            reply = await self.client.command(command, f"{value:02x}")
        except LgSignageError as err:
            raise HomeAssistantError(str(err)) from err
        data = dict(self.data or {})
        data[command] = reply
        self.async_set_updated_data(data)

    async def async_send(self, command: str, data: str) -> str:
        """Send a raw command."""
        try:
            return await self.client.command(command, data)
        except LgSignageError as err:
            raise HomeAssistantError(str(err)) from err

    async def async_set_channel(self, channel: int, tuner: int) -> None:
        """Tune to a channel, then read the state, because the input may change."""
        try:
            await self.client.command(CMD_TUNE, tune_data(channel, tuner))
        except LgSignageCommandError as err:
            raise HomeAssistantError(
                f"The display refused channel {channel}. It may have no TV tuner, or "
                f"no such channel ({err})"
            ) from err
        except LgSignageError as err:
            raise HomeAssistantError(str(err)) from err
        await self.async_request_refresh()

    async def async_turn_off(self) -> None:
        try:
            await self.client.command(CMD_POWER, "00")
        except LgSignageConnectionError:
            pass  # already off
        except LgSignageError as err:
            raise HomeAssistantError(str(err)) from err
        self._stop_wake()
        self.async_set_updated_data({KEY_POWER: False})

    async def async_turn_on(self) -> None:
        """Wake the display. It is off the network, so this needs Wake-on-LAN."""
        entry = self.config_entry
        try:
            # Works when the display is in a network standby mode.
            await self.client.command(CMD_POWER, "01")
        except LgSignageError:
            pass
        mac = entry.data.get(CONF_MAC)
        if mac:
            addresses = [
                entry.options.get(CONF_BROADCAST_ADDRESS, DEFAULT_BROADCAST_ADDRESS),
                entry.data[CONF_HOST],
            ]
            await self.hass.async_add_executor_job(send_wake_on_lan, mac, addresses)
        elif not self.is_on:
            raise HomeAssistantError(
                "The display's MAC address is unknown, so it cannot be woken"
            )
        self._wake_deadline = time.monotonic() + WAKE_TIMEOUT_SECONDS
        self._schedule_wake_check()

    def _schedule_wake_check(self) -> None:
        self._stop_wake()
        self._cancel_wake = async_call_later(
            self.hass, WAKE_RETRY_SECONDS, self._async_wake_check
        )

    async def _async_wake_check(self, _now: Any) -> None:
        self._cancel_wake = None
        await self.async_refresh()
        if not self.is_on and time.monotonic() < self._wake_deadline:
            self._schedule_wake_check()

    @callback
    def _stop_wake(self) -> None:
        if self._cancel_wake is not None:
            self._cancel_wake()
            self._cancel_wake = None

    async def async_shutdown(self) -> None:
        self._stop_wake()
        await super().async_shutdown()
