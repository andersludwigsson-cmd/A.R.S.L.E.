"""A.R.S.L.E. - Automatic Renault Scheduling & Learning Engine."""
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .planner import Planner, remove_data
from .updates import Updates

PLATFORMS = [Platform.BUTTON, Platform.NUMBER, Platform.SENSOR, Platform.SWITCH, Platform.TIME]
type ArsleConfigEntry = ConfigEntry[Planner]


async def async_setup_entry(hass: HomeAssistant, entry: ArsleConfigEntry) -> bool:
    planner = entry.runtime_data = Planner(hass, entry)
    await planner.load()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    planner.start()
    Updates(hass, planner).start(entry)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ArsleConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ArsleConfigEntry) -> None:
    await remove_data(hass, entry)
