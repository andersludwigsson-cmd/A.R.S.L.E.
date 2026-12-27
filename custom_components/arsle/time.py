"""The departures, close at hand. The same values as in the settings dialog."""
from datetime import time

from homeassistant.components.time import TimeEntity

from .const import DEPARTURE, WEEKEND
from .entity import ArsleEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities(Departure(entry.runtime_data, "time", key) for key in (DEPARTURE, WEEKEND))


class Departure(ArsleEntity, TimeEntity):
    @property
    def native_value(self):
        return time.fromisoformat(self.planner.setting(self.key) or self.planner.setting(DEPARTURE))

    async def async_set_value(self, value: time) -> None:
        self.planner.change_setting(self.key, value.isoformat())
