"""Sensors for LG signage displays."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import CMD_TEMPERATURE
from .coordinator import LgSignageConfigEntry, LgSignageCoordinator
from .entity import LgSignageEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LgSignageConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    # Signage models do not list this command, but commercial TVs were asked for it.
    if not coordinator.is_tv or coordinator.supports(CMD_TEMPERATURE):
        async_add_entities([LgTemperatureSensor(coordinator)])


class LgTemperatureSensor(LgSignageEntity, SensorEntity):
    """Internal temperature reported by the display."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _command = CMD_TEMPERATURE

    def __init__(self, coordinator: LgSignageCoordinator) -> None:
        super().__init__(coordinator, "temperature")

    @property
    def native_value(self) -> int | None:
        return self.coordinator.value(CMD_TEMPERATURE)
