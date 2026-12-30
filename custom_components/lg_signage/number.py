"""Picture level numbers for LG signage displays."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import (
    CMD_BACKLIGHT,
    CMD_BALANCE,
    CMD_BRIGHTNESS,
    CMD_COLOR,
    CMD_COLOR_TEMPERATURE,
    CMD_CONTRAST,
    CMD_SHARPNESS,
    CMD_TINT,
    capability_values,
)
from .coordinator import LgSignageConfigEntry, LgSignageCoordinator
from .entity import LgSignageEntity


@dataclass(frozen=True, kw_only=True)
class LgNumberDescription(NumberEntityDescription):
    command: str
    default_max: int = 100


NUMBERS: tuple[LgNumberDescription, ...] = (
    LgNumberDescription(key="backlight", command=CMD_BACKLIGHT),
    LgNumberDescription(
        key="brightness", command=CMD_BRIGHTNESS, entity_category=EntityCategory.CONFIG
    ),
    LgNumberDescription(
        key="contrast", command=CMD_CONTRAST, entity_category=EntityCategory.CONFIG
    ),
    LgNumberDescription(
        key="color", command=CMD_COLOR, entity_category=EntityCategory.CONFIG
    ),
    LgNumberDescription(
        key="tint", command=CMD_TINT, entity_category=EntityCategory.CONFIG
    ),
    LgNumberDescription(
        key="color_temperature",
        command=CMD_COLOR_TEMPERATURE,
        entity_category=EntityCategory.CONFIG,
    ),
    LgNumberDescription(
        key="balance", command=CMD_BALANCE, entity_category=EntityCategory.CONFIG
    ),
    LgNumberDescription(
        key="sharpness",
        command=CMD_SHARPNESS,
        default_max=50,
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
        LgNumber(coordinator, description)
        for description in NUMBERS
        if coordinator.supports(description.command)
    )


class LgNumber(LgSignageEntity, NumberEntity):
    entity_description: LgNumberDescription
    _attr_mode = NumberMode.SLIDER
    _attr_native_step = 1

    def __init__(
        self, coordinator: LgSignageCoordinator, description: LgNumberDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._command = description.command
        # The capability list gives the range as <min><max>, e.g. "0064".
        limits = capability_values(coordinator.capabilities.get(description.command))
        self._attr_native_min_value = limits[0] if len(limits) == 2 else 0
        self._attr_native_max_value = (
            limits[1] if len(limits) == 2 else description.default_max
        )

    @property
    def native_value(self) -> float | None:
        return self.coordinator.value(self._command)

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set(self._command, round(value))
