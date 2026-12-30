"""LG signage display integration (RS-232C command set over TCP)."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant

from .api import DEFAULT_PORT, LgSignageClient
from .const import CONF_SCAN_NOW, CONF_SET_ID
from .coordinator import LgSignageConfigEntry, LgSignageCoordinator

PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.MEDIA_PLAYER,
    Platform.NUMBER,
    Platform.REMOTE,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: LgSignageConfigEntry) -> bool:
    """Set up a display. It may be switched off, which is not an error."""
    client = LgSignageClient(
        entry.data[CONF_HOST],
        entry.data.get(CONF_PORT, DEFAULT_PORT),
        entry.data.get(CONF_SET_ID, 1),
    )
    coordinator = LgSignageCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    if entry.data.get(CONF_SCAN_NOW) and coordinator.is_on:
        # Asked for when the display was added.
        coordinator.async_start_scan(inputs=True, channels=True)
    return True


async def _async_reload(hass: HomeAssistant, entry: LgSignageConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: LgSignageConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
