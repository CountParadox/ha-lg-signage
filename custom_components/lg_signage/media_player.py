"""Media player: power, input, volume and mute, plus the channel and raw command actions."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.core import HomeAssistant, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_platform
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import CMD_INPUT, CMD_MUTE, CMD_VOLUME, capability_values
from .const import (
    DEFAULT_TUNER,
    INPUTS,
    MAX_ANALOG_CHANNEL,
    MAX_CHANNEL,
    SERVICE_SEND_COMMAND,
    SERVICE_SET_CHANNEL,
    TUNERS,
)
from .coordinator import LgSignageConfigEntry, LgSignageCoordinator
from .entity import LgSignageEntity

# Inputs offered when the display does not list its own.
DEFAULT_INPUTS = [0x90, 0x91, 0xC0]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LgSignageConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([LgSignageMediaPlayer(entry.runtime_data)])

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_SEND_COMMAND,
        {
            vol.Required("command"): vol.All(cv.string, vol.Length(min=2, max=2)),
            vol.Optional("data", default="ff"): cv.string,
        },
        "async_send_command",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_SET_CHANNEL,
        {
            vol.Required("channel"): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=MAX_CHANNEL)
            ),
            vol.Optional("tuner", default=DEFAULT_TUNER): vol.In(TUNERS),
        },
        "async_set_channel",
    )


class LgSignageMediaPlayer(LgSignageEntity, MediaPlayerEntity):
    """The display."""

    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.TV
    _needs_power = False

    def __init__(self, coordinator: LgSignageCoordinator) -> None:
        super().__init__(coordinator, "display")
        self._attr_translation_key = None

        features = MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF
        if coordinator.supports(CMD_VOLUME):
            features |= (
                MediaPlayerEntityFeature.VOLUME_SET
                | MediaPlayerEntityFeature.VOLUME_STEP
            )
        if coordinator.supports(CMD_MUTE):
            features |= MediaPlayerEntityFeature.VOLUME_MUTE
        if coordinator.supports(CMD_INPUT):
            features |= MediaPlayerEntityFeature.SELECT_SOURCE
        self._attr_supported_features = features

        # One source per input name; the first code listed for a name is used to
        # select it (the display lists the plain variant before the PC variant).
        codes = capability_values(coordinator.capabilities.get(CMD_INPUT))
        self._sources: dict[str, int] = {}
        for code in codes or DEFAULT_INPUTS:
            self._sources.setdefault(INPUTS.get(code, f"Input {code:02X}"), code)
        self._attr_source_list = list(self._sources)

    @property
    def state(self) -> MediaPlayerState:
        return MediaPlayerState.ON if self.coordinator.is_on else MediaPlayerState.OFF

    @property
    def source(self) -> str | None:
        code = self.coordinator.value(CMD_INPUT)
        if code is None:
            return None
        return INPUTS.get(code, f"Input {code:02X}")

    @property
    def volume_level(self) -> float | None:
        volume = self.coordinator.value(CMD_VOLUME)
        return None if volume is None else volume / 100

    @property
    def is_volume_muted(self) -> bool | None:
        mute = self.coordinator.value(CMD_MUTE)
        # The display reports 00 for muted and 01 for sound on.
        return None if mute is None else mute == 0

    async def async_turn_on(self) -> None:
        await self.coordinator.async_turn_on()

    async def async_turn_off(self) -> None:
        await self.coordinator.async_turn_off()

    async def async_select_source(self, source: str) -> None:
        if source not in self._sources:
            raise ServiceValidationError(f"Unknown input: {source}")
        await self.coordinator.async_set(CMD_INPUT, self._sources[source])

    async def async_set_volume_level(self, volume: float) -> None:
        await self.coordinator.async_set(CMD_VOLUME, round(volume * 100))

    async def async_volume_up(self) -> None:
        volume = self.coordinator.value(CMD_VOLUME) or 0
        await self.coordinator.async_set(CMD_VOLUME, min(100, volume + 1))

    async def async_volume_down(self) -> None:
        volume = self.coordinator.value(CMD_VOLUME) or 0
        await self.coordinator.async_set(CMD_VOLUME, max(0, volume - 1))

    async def async_mute_volume(self, mute: bool) -> None:
        await self.coordinator.async_set(CMD_MUTE, 0 if mute else 1)

    async def async_send_command(self, command: str, data: str) -> ServiceResponse:
        """Send any command from the LG control manual and return the reply data."""
        return {"response": await self.coordinator.async_send(command.lower(), data)}

    async def async_set_channel(self, channel: int, tuner: str) -> None:
        """Tune the display's own TV tuner."""
        if tuner.startswith("analog") and channel > MAX_ANALOG_CHANNEL:
            raise ServiceValidationError(
                f"Analog channels go up to {MAX_ANALOG_CHANNEL}, not {channel}"
            )
        await self.coordinator.async_set_channel(channel, TUNERS[tuner])
