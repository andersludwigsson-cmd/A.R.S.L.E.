"""Manual start, climate, vehicle test and a fresh start for the learning."""
from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory

from .entity import ArsleEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities(ArsleButton(entry.runtime_data, "button", key) for key in ("start", "climate", "verify", "reset", "test_notice"))


class ArsleButton(ArsleEntity, ButtonEntity):
    def __init__(self, planner, platform, key) -> None:
        super().__init__(planner, platform, key)
        if key in ("verify", "reset", "test_notice"):
            self._attr_entity_category = EntityCategory.CONFIG

    async def async_press(self) -> None:
        if self.key == "climate":
            await self.planner.climate()
        elif self.key == "test_notice":
            await self.planner.test_notice()
        else:
            await self.planner.update(self.key)
