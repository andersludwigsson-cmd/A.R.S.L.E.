"""Shared by all A.R.S.L.E. entities."""
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .planner import Planner


class ArsleEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, planner: Planner, platform: str, key: str) -> None:
        self.planner, self.key = planner, key
        self._attr_translation_key = key
        self._attr_unique_id = f"{planner.entry.entry_id}_{key}"
        self.entity_id = f"{platform}.{DOMAIN}_{key}"  # short ids, whatever the language or car name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, planner.entry.entry_id)}, name=planner.entry.title,
            model="Automatic Renault Scheduling & Learning Engine", entry_type=DeviceEntryType.SERVICE)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.planner.listen(self.async_write_ha_state))
