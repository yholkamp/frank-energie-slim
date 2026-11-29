from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.event import async_track_time_interval

from .api import FrankEnergie
from .const import DOMAIN, HISTORY_INTERVAL
from .coordinator import FrankSlimCoordinator

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Frank Energie from a config entry."""
    coordinator = FrankSlimCoordinator(hass, entry, FrankEnergie())
    try:
        await coordinator.async_discover()
    except Exception as err:
        raise ConfigEntryNotReady(f"Could not connect to Frank Energie: {err}") from err
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(async_track_time_interval(hass, coordinator.async_refresh_history, HISTORY_INTERVAL))
    entry.async_create_background_task(hass, coordinator.async_refresh_history(), f"{DOMAIN}_history")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unloaded
