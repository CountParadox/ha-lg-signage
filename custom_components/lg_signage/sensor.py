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
    async_add_entities([LgTemperatureSensor(entry.runtime_data)])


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
