"""Base entity for LG signage displays."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_MAC
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_FIRMWARE, CONF_MODEL, CONF_SERIAL, DOMAIN, MANUFACTURER
from .coordinator import LgSignageCoordinator


class LgSignageEntity(CoordinatorEntity[LgSignageCoordinator]):
    """Common device info and availability."""

    _attr_has_entity_name = True
    # Command whose value this entity shows; unavailable while the display is off.
    _command: str | None = None
    _needs_power = True

    def __init__(self, coordinator: LgSignageCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        data = entry.data
        device_id = entry.unique_id or entry.entry_id
        self._attr_unique_id = f"{device_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            manufacturer=MANUFACTURER,
            model=data.get(CONF_MODEL),
            name=entry.title,
            sw_version=data.get(CONF_FIRMWARE),
            serial_number=data.get(CONF_SERIAL),
            configuration_url=f"https://{data[CONF_HOST]}",
            connections=(
                {(CONNECTION_NETWORK_MAC, data[CONF_MAC])} if data.get(CONF_MAC) else set()
            ),
        )

    @property
    def available(self) -> bool:
        if not super().available:
            return False
        if self._needs_power and not self.coordinator.is_on:
            return False
        if self._command is not None:
            return self.coordinator.data.get(self._command) is not None
        return True
