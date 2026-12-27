"""The departure, close at hand. The same value as in the settings dialog."""
from datetime import time

from homeassistant.components.time import TimeEntity

from .const import DEPARTURE
from .entity import ArsleEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([Departure(entry.runtime_data, "time", DEPARTURE)])


class Departure(ArsleEntity, TimeEntity):
    @property
    def native_value(self):
        return time.fromisoformat(self.planner.setting(DEPARTURE))

    async def async_set_value(self, value: time) -> None:
        self.planner.change_setting(DEPARTURE, value.isoformat())
