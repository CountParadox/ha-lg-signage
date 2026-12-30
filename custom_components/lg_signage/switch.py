"""Switches for LG signage displays."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import (
    CMD_OSD,
    CMD_REMOTE_LOCK,
    CMD_SCREEN_OFF,
    CMD_WAKE_ON_LAN,
    capability_values,
)
from .coordinator import LgSignageConfigEntry, LgSignageCoordinator
from .entity import LgSignageEntity


@dataclass(frozen=True, kw_only=True)
class LgSwitchDescription(SwitchEntityDescription):
    command: str
    on_value: int = 1
    # Only for displays that list on_value for the command.
    must_be_listed: bool = False


SWITCHES: tuple[LgSwitchDescription, ...] = (
    # Blanks the panel while the display stays on and reachable.
    LgSwitchDescription(key="screen_off", command=CMD_SCREEN_OFF),
    # Hides the picture but still shows on-screen messages.
    LgSwitchDescription(
        key="video_mute", command=CMD_SCREEN_OFF, on_value=0x10, must_be_listed=True
    ),
    LgSwitchDescription(
        key="remote_lock", command=CMD_REMOTE_LOCK, entity_category=EntityCategory.CONFIG
    ),
    LgSwitchDescription(
        key="osd", command=CMD_OSD, entity_category=EntityCategory.CONFIG
    ),
    # Must stay on for the display to be switched on over the network.
    LgSwitchDescription(
        key="wake_on_lan",
        command=CMD_WAKE_ON_LAN,
        entity_category=EntityCategory.CONFIG,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LgSignageConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        LgSwitch(coordinator, description)
        for description in SWITCHES
        if coordinator.supports(description.command)
        and (
            not description.must_be_listed
            or description.on_value
            in capability_values(coordinator.capabilities.get(description.command))
        )
    )


class LgSwitch(LgSignageEntity, SwitchEntity):
    entity_description: LgSwitchDescription

    def __init__(
        self, coordinator: LgSignageCoordinator, description: LgSwitchDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._command = description.command

    @property
    def is_on(self) -> bool | None:
        value = self.coordinator.value(self._command)
        return None if value is None else value == self.entity_description.on_value

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set(
            self._command, self.entity_description.on_value
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set(self._command, 0)
