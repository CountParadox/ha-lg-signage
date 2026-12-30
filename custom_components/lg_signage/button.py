"""Buttons that scan a display for its inputs and channels."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import LgSignageConfigEntry, LgSignageCoordinator
from .entity import LgSignageEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LgSignageConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    buttons: list[LgScanButton] = []
    if coordinator.is_tv:  # signage models list their inputs
        buttons.append(LgScanButton(coordinator, "scan_inputs", inputs=True))
    if coordinator.is_tv or coordinator.has_tuner:
        buttons.append(LgScanButton(coordinator, "scan_channels", channels=True))
    async_add_entities(buttons)


class LgScanButton(LgSignageEntity, ButtonEntity):
    """Starts a scan. The display visibly switches while it runs."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self, coordinator: LgSignageCoordinator, key: str, **scan: bool
    ) -> None:
        super().__init__(coordinator, key)
        self._scan = scan

    async def async_press(self) -> None:
        self.coordinator.async_start_scan(**self._scan)
