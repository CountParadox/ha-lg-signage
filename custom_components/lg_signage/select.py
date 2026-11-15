"""Mode selects for LG signage displays."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import (
    CMD_ASPECT,
    CMD_ENERGY_SAVING,
    CMD_PICTURE_MODE,
    CMD_SOUND_MODE,
    capability_values,
)
from .const import ASPECT_RATIOS, ENERGY_SAVING, PICTURE_MODES, SOUND_MODES
from .coordinator import LgSignageConfigEntry, LgSignageCoordinator
from .entity import LgSignageEntity


@dataclass(frozen=True, kw_only=True)
class LgSelectDescription(SelectEntityDescription):
    command: str
    values: dict[int, str]
    # True when the capability is a <min><max> range rather than a list of codes.
    ranged: bool = False


SELECTS: tuple[LgSelectDescription, ...] = (
    LgSelectDescription(
        key="picture_mode", command=CMD_PICTURE_MODE, values=PICTURE_MODES
    ),
    LgSelectDescription(
        key="energy_saving", command=CMD_ENERGY_SAVING, values=ENERGY_SAVING
    ),
    LgSelectDescription(
        key="sound_mode",
        command=CMD_SOUND_MODE,
        values=SOUND_MODES,
        entity_category=EntityCategory.CONFIG,
    ),
    LgSelectDescription(
        key="aspect_ratio",
        command=CMD_ASPECT,
        values=ASPECT_RATIOS,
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
        LgSelect(coordinator, description)
        for description in SELECTS
        if coordinator.supports(description.command)
    )


class LgSelect(LgSignageEntity, SelectEntity):
    entity_description: LgSelectDescription

    def __init__(
        self, coordinator: LgSignageCoordinator, description: LgSelectDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._command = description.command
        # Offer the codes the display lists, in its order; fall back to all known.
        listed = capability_values(coordinator.capabilities.get(description.command))
        codes = [c for c in listed if c in description.values] or list(
            description.values
        )
        self._codes = {description.values[c]: c for c in codes}
        self._attr_options = list(self._codes)

    @property
    def current_option(self) -> str | None:
        value = self.coordinator.value(self._command)
        return self.entity_description.values.get(value)

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set(self._command, self._codes[option])
