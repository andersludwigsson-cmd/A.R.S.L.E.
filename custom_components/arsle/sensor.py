"""What A.R.S.L.E. knows and what it is about to do."""
from homeassistant.components.sensor import SensorDeviceClass as Class, SensorEntity
from homeassistant.const import EntityCategory

from .const import CURRENCY
from .entity import ArsleEntity

PARALLEL_UPDATES = 0
TEXT = ("decision", "connection", "charge_state", "on_time")
TIMES = ("planned_start", "planned_end", "eta")
PERIODS = ("last", "week", "month", "year")
# key: (unit, device class)
DETAILS = {"report_time": (None, Class.TIMESTAMP), "confidence": (None, None), "rate": ("%/h", None), "samples": (None, None),
           "command": (None, None), "last_event": (None, None), "vehicle_test": (None, None), "program": (None, None),
           "program_next": (None, Class.TIMESTAMP), "car_program": (None, None)}


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    planner = entry.runtime_data
    add = lambda key, unit=None, kind=None, category=None: ArsleSensor(planner, key, unit, kind, category)
    async_add_entities([
        *(add(key) for key in TEXT),
        add("battery", "%", Class.BATTERY),
        *(add(key, None, Class.TIMESTAMP) for key in TIMES),
        *(add(f"energy_{p}", "kWh", Class.ENERGY) for p in PERIODS),
        *(add(f"cost_{p}", CURRENCY, Class.MONETARY) for p in PERIODS),
        add("cost_per_100_km", CURRENCY),
        *(add(key, unit, kind, EntityCategory.DIAGNOSTIC) for key, (unit, kind) in DETAILS.items())])


class ArsleSensor(ArsleEntity, SensorEntity):
    def __init__(self, planner, key, unit, kind, category) -> None:
        super().__init__(planner, "sensor", key)
        self._unit = unit
        self._attr_device_class = kind
        self._attr_entity_category = category
        if key in ("battery", "rate") or key.startswith("cost_per"):
            self._attr_suggested_display_precision = 1 if key != "battery" else 0

    @property
    def native_unit_of_measurement(self):
        if self._unit != CURRENCY:
            return self._unit
        currency = self.planner.setting(CURRENCY)
        return f"{currency}/100 km" if self.key == "cost_per_100_km" else currency

    @property
    def native_value(self):
        value = self.planner.state.get(self.key)
        return value[:255] if isinstance(value, str) else value

    @property
    def extra_state_attributes(self):
        return {"log": self.planner.state.get("log", [])} if self.key == "last_event" else None
