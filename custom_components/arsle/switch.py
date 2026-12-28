"""Automatic charging, test mode, charging away from home, the phone, one full charge and the program in the car."""
from homeassistant.components.switch import SwitchEntity

from .entity import ArsleEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities(ArsleSwitch(entry.runtime_data, "switch", key) for key in ("automatic", "test_mode", "away", "notify", "humor", "full", "own_program"))


class ArsleSwitch(ArsleEntity, SwitchEntity):
    @property
    def is_on(self) -> bool:
        return self.planner.is_on(self.key)

    async def async_turn_on(self, **kwargs) -> None:
        await self.planner.turn(self.key, True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.planner.turn(self.key, False)
