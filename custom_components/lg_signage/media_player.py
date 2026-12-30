"""Media player: power, input, volume and mute, plus the channel and raw command actions."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.media_player import (
    BrowseMedia,
    MediaClass,
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.core import HomeAssistant, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_platform
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import (
    CMD_INPUT,
    CMD_KEY,
    CMD_MUTE,
    CMD_VOLUME,
    INPUT_TV,
    TUNER_RADIO,
    TUNER_TV,
    capability_values,
)
from .const import (
    DEFAULT_TUNER,
    KEYS,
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
        if coordinator.has_tuner:
            features |= (
                MediaPlayerEntityFeature.PLAY_MEDIA
                | MediaPlayerEntityFeature.BROWSE_MEDIA
                | MediaPlayerEntityFeature.NEXT_TRACK
                | MediaPlayerEntityFeature.PREVIOUS_TRACK
            )
        self._attr_supported_features = features

        # One source per input name; the first code listed for a name is used to
        # select it (the display lists the plain variant before the PC variant).
        codes = capability_values(coordinator.capabilities.get(CMD_INPUT))
        self._sources: dict[str, int] = {}
        for code in codes or DEFAULT_INPUTS:
            self._sources.setdefault(self._input_name(code), code)
        self._attr_source_list = list(self._sources)

    def _input_name(self, code: int) -> str:
        return self.coordinator.input_names.get(code, f"Input {code:02X}")

    @property
    def state(self) -> MediaPlayerState:
        return MediaPlayerState.ON if self.coordinator.is_on else MediaPlayerState.OFF

    @property
    def source(self) -> str | None:
        code = self.coordinator.value(CMD_INPUT)
        return None if code is None else self._input_name(code)

    @property
    def media_content_type(self) -> str | None:
        return MediaType.CHANNEL if self.coordinator.channel else None

    @property
    def media_channel(self) -> str | None:
        """The channel last tuned from here; the display cannot be asked."""
        channel = self.coordinator.channel
        return str(channel[0]) if channel else None

    @property
    def media_title(self) -> str | None:
        channel = self.media_channel
        return f"Channel {channel}" if channel else None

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

    async def async_media_next_track(self) -> None:
        """Channel up."""
        await self._async_channel_key("channel_up")

    async def async_media_previous_track(self) -> None:
        """Channel down."""
        await self._async_channel_key("channel_down")

    async def _async_channel_key(self, key: str) -> None:
        if self.coordinator.value(CMD_INPUT) != INPUT_TV:
            raise ServiceValidationError("The display is not on its TV input")
        await self.coordinator.async_send(CMD_KEY, f"{KEYS[key]:02x}")

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Tune to a channel: media_id is its number, or "radio:<number>"."""
        if media_type != MediaType.CHANNEL:
            raise ServiceValidationError("Only media type 'channel' can be played")
        kind, _, number = media_id.rpartition(":")
        if (
            kind not in ("", "tv", "radio")
            or not number.isdecimal()
            or int(number) > MAX_CHANNEL
        ):
            raise ServiceValidationError(f"Not a channel number: {media_id}")
        channel = int(number)
        radio = kind == "radio" or (
            not kind and channel in self.coordinator.radio_channels
        )
        await self.coordinator.async_set_channel(
            channel, TUNER_RADIO if radio else TUNER_TV
        )

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """List the channels found by the channel scan."""

        def item(title: str, media_id: str) -> BrowseMedia:
            return BrowseMedia(
                media_class=MediaClass.CHANNEL,
                media_content_type=MediaType.CHANNEL,
                media_content_id=media_id,
                title=title,
                can_play=True,
                can_expand=False,
            )

        coordinator = self.coordinator
        return BrowseMedia(
            media_class=MediaClass.DIRECTORY,
            media_content_type=MediaType.CHANNELS,
            media_content_id="",
            title="Channels",
            can_play=False,
            can_expand=True,
            children_media_class=MediaClass.CHANNEL,
            children=[
                *(item(f"Channel {c}", f"tv:{c}") for c in coordinator.tv_channels),
                *(item(f"Radio {c}", f"radio:{c}") for c in coordinator.radio_channels),
            ],
        )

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
