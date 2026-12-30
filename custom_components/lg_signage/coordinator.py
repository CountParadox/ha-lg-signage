"""Data update coordinator for LG signage displays."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
import time
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_MAC
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import (
    CMD_ASPECT,
    CMD_BACKLIGHT,
    CMD_BALANCE,
    CMD_BRIGHTNESS,
    CMD_COLOR,
    CMD_COLOR_TEMPERATURE,
    CMD_CONTRAST,
    CMD_ENERGY_SAVING,
    CMD_INPUT,
    CMD_KEY,
    CMD_MUTE,
    CMD_OSD,
    CMD_PICTURE_MODE,
    CMD_POWER,
    CMD_REMOTE_LOCK,
    CMD_SCREEN_OFF,
    CMD_SHARPNESS,
    CMD_SOUND_MODE,
    CMD_TEMPERATURE,
    CMD_TINT,
    CMD_TUNE,
    CMD_VOLUME,
    CMD_WAKE_ON_LAN,
    INPUT_TV,
    READ,
    TUNER_RADIO,
    TUNER_TV,
    LgSignageClient,
    LgSignageCommandError,
    LgSignageConnectionError,
    LgSignageError,
    capability_values,
    send_wake_on_lan,
    tune_data,
)
from .const import (
    CHANNEL_KEYS,
    CONF_BROADCAST_ADDRESS,
    CONF_CAPABILITIES,
    CONF_CHANNELS,
    CONF_IS_TV,
    CONF_LAST_CHANNEL,
    CONF_SCAN_INTERVAL,
    CONF_SCAN_NOW,
    DEFAULT_BROADCAST_ADDRESS,
    DEFAULT_LAST_CHANNEL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    INPUT_LAG_SECONDS,
    INPUTS,
    TV_INPUTS,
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
    CMD_TINT,
    CMD_COLOR_TEMPERATURE,
    CMD_SHARPNESS,
    CMD_BALANCE,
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
        # A commercial TV: no capability list, but a tuner and plain inputs.
        self.is_tv: bool = entry.data.get(CONF_IS_TV, False)
        self.input_names = TV_INPUTS if self.is_tv else INPUTS
        channels = entry.data.get(CONF_CHANNELS, {})
        self.tv_channels: list[int] = channels.get("tv", [])
        self.radio_channels: list[int] = channels.get("radio", [])
        # (channel, tuner) last tuned from here. The display cannot be asked.
        self.channel: tuple[int, int] | None = None
        self._tuned_at = float("-inf")
        self._scan_task: Any = None
        self._wake_deadline = 0.0
        self._cancel_wake: Any = None

    def supports(self, command: str) -> bool:
        """True if the display lists the command (or sent no list at all)."""
        return not self.capabilities or command in self.capabilities

    @property
    def polled_commands(self) -> list[str]:
        commands = [c for c in OPTIONAL_COMMANDS if self.supports(c)]
        if not self.is_tv or self.supports(CMD_TEMPERATURE):
            commands.extend(ALWAYS_COMMANDS)
        return [CMD_POWER, *commands]

    @property
    def has_tuner(self) -> bool:
        """True if the display has a TV input."""
        return INPUT_TV in capability_values(self.capabilities.get(CMD_INPUT))

    async def _async_update_data(self) -> dict[str, Any]:
        commands = self.polled_commands
        try:
            replies = await self.client.batch([(c, READ) for c in commands])
        except LgSignageConnectionError:
            return {KEY_POWER: False}
        data: dict[str, Any] = dict(zip(commands, replies, strict=True))
        data[KEY_POWER] = data.get(CMD_POWER) == "01"
        if (
            data[KEY_POWER]
            and time.monotonic() - self._tuned_at < INPUT_LAG_SECONDS
        ):
            data[CMD_INPUT] = f"{INPUT_TV:02x}"  # may still be the old input
        if not data[KEY_POWER] or data.get(CMD_INPUT) != f"{INPUT_TV:02x}":
            self.channel = None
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
        if command == CMD_INPUT:
            self._tuned_at = float("-inf")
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
            reply = await self.client.command(command, data)
        except LgSignageError as err:
            raise HomeAssistantError(str(err)) from err
        if command == CMD_TUNE or (
            command == CMD_KEY and data.lower() in {f"{k:02x}" for k in CHANNEL_KEYS}
        ):
            self.channel = None
            self.async_update_listeners()
        return reply

    async def async_set_channel(self, channel: int, tuner: int) -> None:
        """Tune to a channel. This also switches to the TV input."""
        try:
            await self.client.command(CMD_TUNE, tune_data(channel, tuner))
        except LgSignageCommandError as err:
            raise HomeAssistantError(
                f"The display refused channel {channel}. It may have no TV tuner, or "
                f"no such channel ({err})"
            ) from err
        except LgSignageError as err:
            raise HomeAssistantError(str(err)) from err
        self.channel = (channel, tuner)
        self._tuned_at = time.monotonic()
        # Tuning switches to the TV input. Not read back, because of the lag.
        self.async_set_updated_data(
            {**(self.data or {}), KEY_POWER: True, CMD_INPUT: f"{INPUT_TV:02x}"}
        )

    @callback
    def async_start_scan(self, *, inputs: bool = False, channels: bool = False) -> None:
        """Look for inputs and channels in the background."""
        if not self.is_on:
            raise HomeAssistantError("Switch the display on before scanning")
        if self._scan_task is not None and not self._scan_task.done():
            raise HomeAssistantError("A scan is already running")
        self._scan_task = self.config_entry.async_create_background_task(
            self.hass, self._async_scan(inputs, channels), f"{self.name} scan"
        )

    async def _async_scan(self, inputs: bool, channels: bool) -> None:
        entry = self.config_entry
        changes: dict[str, Any] = {}
        summary: list[str] = []
        last = entry.options.get(CONF_LAST_CHANNEL, DEFAULT_LAST_CHANNEL)
        unmute = False
        try:
            original, sound = await self.client.batch(
                [(CMD_INPUT, READ), (CMD_MUTE, READ)]
            )
            before = self.channel
            unmute = sound == "01"
            if unmute:
                await self.client.batch([(CMD_MUTE, "00")])
            has_tuner = self.has_tuner
            if inputs and (codes := await self.client.async_scan_inputs()):
                has_tuner = INPUT_TV in codes
                changes[CONF_CAPABILITIES] = {
                    **self.capabilities,
                    CMD_INPUT: "".join(f"{code:02X}" for code in codes),
                }
                names = [self.input_names.get(c, f"Input {c:02X}") for c in codes]
                summary.append(f"Inputs: {', '.join(names)}.")
            if channels and has_tuner:
                found = await self.client.async_scan_channels(last)
                tv, radio = found[TUNER_TV], found[TUNER_RADIO]
                changes[CONF_CHANNELS] = {"tv": tv, "radio": radio}
                summary.append(f"Channels: {len(tv)} TV, {len(radio)} radio.")
                if original is not None and int(original, 16) != INPUT_TV:
                    await self.client.batch([(CMD_INPUT, original)])
                elif before or tv:
                    await self.client.batch(
                        [(CMD_TUNE, tune_data(*(before or (tv[0], TUNER_TV))))]
                    )
        except LgSignageError as err:
            _LOGGER.warning("Scan of %s stopped: %s", self.client.host, err)
            summary.append(f"The scan did not finish: {err}")
        finally:
            if unmute:
                try:
                    await self.client.batch([(CMD_MUTE, "01")])
                except LgSignageError as err:
                    _LOGGER.warning("Could not unmute %s: %s", self.client.host, err)
        # Let the restored input show before the state is read again.
        await asyncio.sleep(INPUT_LAG_SECONDS)
        persistent_notification.async_create(
            self.hass,
            " ".join(summary) or "Nothing was found.",
            title=f"{entry.title}: scan",
            notification_id=f"{DOMAIN}_{entry.entry_id}_scan",
        )
        data = {k: v for k, v in entry.data.items() if k != CONF_SCAN_NOW}
        # Reloads the entry if anything changed, so that entities list the results.
        if not self.hass.config_entries.async_update_entry(
            entry, data={**data, **changes}
        ):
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
        accepted = False
        try:
            # Works when the display stays on the network in standby.
            await self.client.command(CMD_POWER, "01")
            accepted = True
        except LgSignageError:
            pass
        mac = entry.data.get(CONF_MAC)
        if mac:
            addresses = [
                entry.options.get(CONF_BROADCAST_ADDRESS, DEFAULT_BROADCAST_ADDRESS),
                entry.data[CONF_HOST],
            ]
            await self.hass.async_add_executor_job(send_wake_on_lan, mac, addresses)
        elif not accepted:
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
