"""Asks for everything A.R.S.L.E. needs to know. Nothing about the car or the home is assumed."""
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, selector as sel

from .const import (BATTERY, BEGIN, CABLE_TIME, CAR, COLD, CURRENCY, DEPARTURE, DOMAIN, HEALTH, LOSS, MARGIN, NEUTRAL, POWER, PRICE,
                    TARGET, WEATHER, WEEKEND)
from .planner import renault_entities


def _number(low, high, step, unit=None):
    config = sel.NumberSelectorConfig(min=low, max=high, step=step, mode=sel.NumberSelectorMode.BOX)
    if unit:
        config["unit_of_measurement"] = unit
    return sel.NumberSelector(config)


CAR_FIELDS = {
    vol.Required(BATTERY): _number(5, 200, 0.1, "kWh"),
    vol.Required(HEALTH): _number(40, 100, 1, "%"),
    vol.Required(POWER): _number(1, 50, 0.1, "kW"),
    vol.Required(LOSS): _number(0, 40, 1, "%")}
PLAN_FIELDS = {
    vol.Required(TARGET): _number(20, 100, 1, "%"),
    vol.Required(DEPARTURE): sel.TimeSelector(),
    vol.Optional(WEEKEND): sel.TimeSelector()}
TUNING_FIELDS = {
    vol.Required(MARGIN): _number(0, 180, 5, "min"),
    vol.Required(COLD): _number(0, 100, 1, "%"),
    vol.Optional(CABLE_TIME): sel.TimeSelector()}


def _home_fields():
    return {
        vol.Optional(PRICE): _number(0, 10000, "any"),
        vol.Required(CURRENCY): sel.TextSelector(),
        vol.Optional(WEATHER): sel.EntitySelector(sel.EntitySelectorConfig(domain="weather"))}


class ArsleConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._car = ""
        self._name = ""
        self._settings: dict = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return ArsleOptionsFlow()

    async def async_step_user(self, user_input=None):
        if not self.hass.config_entries.async_loaded_entries("renault"):
            return await self.async_step_renault()
        errors = {}
        if user_input:
            found = renault_entities(self.hass, user_input[CAR])
            if "battery_level" not in found or "plugged_in" not in found:
                errors["base"] = "not_electric"
            elif "start_charge" not in found:
                errors["base"] = "no_start_button"
            else:
                self._car = user_input[CAR]
                await self.async_set_unique_id(self._car)
                self._abort_if_unique_id_configured()
                device = dr.async_get(self.hass).async_get(self._car)
                self._name = device.name_by_user or device.name or "Renault"
                return await self.async_step_car()
        schema = vol.Schema({vol.Required(CAR): sel.DeviceSelector(sel.DeviceSelectorConfig(filter={"integration": "renault"}))})
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_renault(self, user_input=None):
        """The sign-in belongs to the Renault integration. Show the way there, and go on when it is done."""
        if user_input is not None and self.hass.config_entries.async_loaded_entries("renault"):
            return await self.async_step_user()
        return self.async_show_form(
            step_id="renault", data_schema=vol.Schema({}), errors={"base": "renault_missing"} if user_input is not None else {},
            description_placeholders={"link": "https://my.home-assistant.io/redirect/config_flow_start/?domain=renault"})

    async def async_step_car(self, user_input=None):
        if user_input:
            self._settings.update(user_input)
            return await self.async_step_plan()
        return self.async_show_form(step_id="car", data_schema=vol.Schema(CAR_FIELDS))

    async def async_step_plan(self, user_input=None):
        if user_input:
            self._settings.update(user_input)
            return await self.async_step_home()
        return self.async_show_form(step_id="plan", data_schema=vol.Schema(PLAN_FIELDS))

    async def async_step_home(self, user_input=None):
        if user_input:
            self._settings.update(user_input)
            return await self.async_step_choices()
        schema = self.add_suggested_values_to_schema(
            vol.Schema(_home_fields()), {CURRENCY: self.hass.config.currency})
        return self.async_show_form(step_id="home", data_schema=schema)

    async def async_step_choices(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(
                title=f"A.R.S.L.E. {self._name}", data={CAR: self._car, BEGIN: user_input}, options=self._settings,
                description="next")
        schema = vol.Schema({
            vol.Required("own_program", default=False): sel.BooleanSelector(),
            vol.Required("notify", default=False): sel.BooleanSelector()})
        return self.async_show_form(step_id="choices", data_schema=schema, last_step=True)


class ArsleOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input:
            return self.async_create_entry(data=user_input)
        schema = vol.Schema({**CAR_FIELDS, **PLAN_FIELDS, **_home_fields(), **TUNING_FIELDS})
        return self.async_show_form(step_id="init", data_schema=self.add_suggested_values_to_schema(
            schema, {**NEUTRAL, **self.config_entry.options}))
