"""The target, close at hand. The same value as in the settings dialog."""
from homeassistant.components.number import NumberEntity, NumberMode

from .const import TARGET
from .entity import ArsleEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([Target(entry.runtime_data, "number", TARGET)])


class Target(ArsleEntity, NumberEntity):
    _attr_native_min_value, _attr_native_max_value, _attr_native_step = 20, 100, 1
    _attr_native_unit_of_measurement = "%"
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self):
        return self.planner.setting(TARGET)

    async def async_set_native_value(self, value: float) -> None:
        self.planner.change_setting(TARGET, value)
