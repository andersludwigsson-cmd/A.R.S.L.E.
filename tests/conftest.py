"""Real Home Assistant + real Renault integration + simulated car behind it."""
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from renault_api.kamereon import models
from renault_api.kamereon.exceptions import KamereonResponseException, QuotaLimitException

ROOT = Path(__file__).parents[1]

VIN = "VF1TESTZOE0000001"
DETAILS = models.KamereonVehicleDetails(raw_data={}, vin=VIN, registrationNumber="TEST", radioCode=None,
    brand=models.KamereonVehicleDetailsGroup({}, "RENAULT", "RENAULT", None), model=models.KamereonVehicleDetailsGroup({}, "X101VE", "ZOE", None),
    energy=models.KamereonVehicleDetailsGroup({}, "ELEC", "ELECTRIC", None), engineEnergyType="ELEC", assets=[])

class Car:
    """Reports only on plug events, charge changes and every 30 min while charging."""
    def __init__(self, now, soc=50):
        self.soc, self.plugged, self.mode, self.charging = float(soc), False, "schedule_mode", False
        self.program = (11*60+30, 570)    # start in UTC, minutes, every day
        self.rate, self.lag, self.km = 12, 3, 1000
        self.obeys = True; self.offline = False; self.rejects = 0; self.lost = 0
        self.sent, self.pending, self.calendar_writes = [], [], 0
        self.seen_mode = self.mode; self.forced = False; self.starts = []; self.mode_writes = 0
        self.climate = []
        self.may_write = False; self.writes_lost = 0; self.quota = 0; self.start_clears = False; self.ignores_program = False; self.programs = []; self.extra_program = False
        self.report(now)
    def report(self, now):
        self.last = dict(timestamp=now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), batteryLevel=int(self.soc),
            plugStatus=int(self.plugged), chargingStatus=1.0 if self.charging else 0.1 if self.plugged and self.mode=="schedule_mode" else 0.0)
        self.reported = now
    def in_program(self, now):
        m = now.hour*60+now.minute; s, l = self.program
        return l and not self.ignores_program and self.mode == "schedule_mode" and ((m-s) % 1440 < l)
    def plug(self, now, on): self.plugged = on; self.charging = False; self.report(now)
    def step(self, now):
        for when, mode in list(self.pending):
            if now >= when: self.pending.remove((when, mode)); self.mode = self.seen_mode = mode
        if not self.plugged: self.forced = False
        for when in list(self.starts):
            if now >= when: self.starts.remove(when); self.forced = self.plugged
        want = self.plugged and self.obeys and self.soc < 100 and (self.forced or self.mode == "always_charging" or self.in_program(now))
        if self.charging: self.soc = min(100, self.soc+self.rate/60)
        if want != self.charging: self.charging = bool(want); self.report(now)
        elif self.charging and now-self.reported >= timedelta(minutes=30): self.report(now)

class FakeVehicle:
    def __init__(self, car): self.car = car
    def _up(self):
        if self.car.offline: raise KamereonResponseException("offline", "offline")
    async def supports_endpoint(self, e): return DETAILS.supports_endpoint(e)
    async def get_details(self): return DETAILS
    async def get_battery_status(self):
        self._up(); f = dict.fromkeys(models.KamereonVehicleBatteryStatusData.__dataclass_fields__); f.pop("raw_data")
        return models.KamereonVehicleBatteryStatusData(raw_data={}, **{**f, **self.car.last})
    async def get_charge_mode(self):
        self._up()
        if self.car.quota: self.car.quota -= 1; raise QuotaLimitException("err.func.wired.overloaded", "quota")
        return models.KamereonVehicleChargeModeData(raw_data={}, chargeMode=self.car.seen_mode)
    async def get_cockpit(self):
        self._up(); f = dict.fromkeys(models.KamereonVehicleCockpitData.__dataclass_fields__); f.pop("raw_data"); f["totalMileage"]=self.car.km
        return models.KamereonVehicleCockpitData(raw_data={}, **f)
    async def get_hvac_status(self):
        f = dict.fromkeys(models.KamereonVehicleHvacStatusData.__dataclass_fields__); f.pop("raw_data")
        return models.KamereonVehicleHvacStatusData(raw_data={}, **f)
    async def get_charge_schedule(self):
        self._up(); s, l = self.car.program
        return {"calendar": {d: [dict(startTime=f"{s//60:02}{s%60:02}", duration=l, activationState=self.car.mode == "schedule_mode")] if l else [] for d in
                ("monday","tuesday","wednesday","thursday","friday","saturday","sunday")}}
    async def get_charging_settings(self): raise KamereonResponseException("err.func", "not available")
    async def set_charge_schedules(self, schedules):
        """One time for all days. Turns the program on, as seen on the real car."""
        self._up(); c = self.car; c.calendar_writes += 1
        if not c.may_write: raise KamereonResponseException("err.tech.500", "refused")
        if c.writes_lost: c.writes_lost -= 1; return
        (s,) = schedules; days = {(getattr(s, d).startTime, getattr(s, d).duration) for d in ("monday","tuesday","wednesday","thursday","friday","saturday","sunday")}
        (start, length), = days; assert s.id == 1 and s.activated and len(start) == 7 and start[0] == "T" and start[-1] == "Z" and length % 15 == 0 and int(start[4:6]) % 15 == 0
        c.program = (int(start[1:3])*60+int(start[4:6]), length); c.programs.append((dt.now().strftime("%H:%M"), start[1:6], length))
        c.mode = c.seen_mode = "schedule_mode"; c.forced = False
    async def set_charge_mode(self, mode): self.car.mode_writes += 1
    async def set_ac_start(self, temperature, when=None): self._up(); self.car.climate.append(temperature)
    async def set_charge_start(self, when=None):
        self._up(); c = self.car; now = dt.utcnow(); c.sent.append(now)
        if c.rejects: c.rejects -= 1; raise KamereonResponseException("err.func", "rejected")
        if c.lost: c.lost -= 1; return
        c.starts.append(now+timedelta(minutes=c.lag))
        if c.start_clears: c.mode = c.seen_mode = "always_charging"

# An invented car and home.
SETTINGS = dict(battery_kwh=52, battery_health=95, charging_power_kw=7.4, charging_loss=12, target=80, departure="07:30:00",
                price=0.3, currency="EUR", margin=15, cold=0)


class World:
    def __init__(self, hass, freezer, car, storage, device): self.hass, self.fz, self.car, self.storage, self.device = hass, freezer, car, storage, device; self.entry = None
    def s(self, key): return self.hass.states.get("sensor.arsle_"+key).state
    def on(self, key): return self.hass.states.get("switch.arsle_"+key).state == "on"
    async def call(self, domain, service, **data):
        await self.hass.services.async_call(domain, service, data, blocking=True); await self.hass.async_block_till_done()
    async def set(self, key, on=True): await self.call("switch", "turn_on" if on else "turn_off", entity_id="switch.arsle_"+key)
    async def press(self, key): await self.call("button", "press", entity_id="button.arsle_"+key)
    async def run(self, minutes=None, until=None, limit=1500):
        for i in range(minutes or limit):
            self.fz.tick(timedelta(minutes=1)); self.car.step(dt.utcnow())
            async_fire_time_changed(self.hass, dt.utcnow()); await self.hass.async_block_till_done()
            if until and until(): return i+1
        assert not until, "condition not reached: "+str({k: self.s(k) for k in ("decision", "command", "last_event")})
    async def to(self, clock): await self.run(until=lambda: dt.now().strftime("%H:%M") == clock)
    @property
    def data(self): return self.entry.runtime_data.data
    def note(self):
        from homeassistant.components.persistent_notification import _async_get_or_create_notifications as g
        return " ".join(n["message"] for k, n in g(self.hass).items() if k.startswith("arsle"))
    async def install(self, tested=True, options=None):
        self.entry = MockConfigEntry(domain="arsle", title="A.R.S.L.E. Test", entry_id="test", unique_id=self.device, data=dict(device_id=self.device), options=options or SETTINGS)
        if tested: self.storage["arsle.test"] = dict(version=1, minor_version=1, key="arsle.test", data=dict(proof=1))
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup("test"); await self.hass.async_block_till_done()


@pytest.fixture(name="mock_bluetooth_adapters", autouse=True)
def _no_bluetooth(): yield   # irrelevant here

@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations): yield

@pytest.fixture
def start_at(): return "2026-12-26T15:00:00+00:00"

@pytest.fixture
async def bare(hass, freezer, hass_storage, start_at):
    """Home Assistant with a car in the Renault integration, but without A.R.S.L.E."""
    freezer.move_to(datetime.fromisoformat(start_at))
    await hass.config.async_set_time_zone("Europe/Paris"); await hass.config.async_update(currency="EUR")
    dst = Path(hass.config.config_dir)/"custom_components/arsle"
    shutil.rmtree(dst, ignore_errors=True); shutil.copytree(ROOT/"custom_components/arsle", dst)
    car = Car(dt.utcnow())
    entry = MockConfigEntry(domain="renault", data=dict(username="a", password="b", kamereon_account_id="c", locale="en_GB", login_token="t"))
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("sensor", "renault", (VIN+"_battery_last_activity").lower(), config_entry=entry)
    account = NS(account_id="c")
    async def vehicles(): return NS(vehicleLinks=[models.KamereonVehiclesLink({}, VIN, DETAILS)])
    async def api_vehicle(vin): return FakeVehicle(car)
    async def api_account(self, _id): return account
    account.get_vehicles, account.get_api_vehicle = vehicles, api_vehicle
    with patch("renault_api.renault_client.RenaultClient.get_api_account", api_account):
        await async_setup_component(hass, "homeassistant", {})
        assert await hass.config_entries.async_setup(entry.entry_id); await hass.async_block_till_done()
        device = next(e.device_id for e in er.async_get(hass).entities.values() if e.platform == "renault" and e.device_id)
        w = World(hass, freezer, car, hass_storage, device)
        yield w
        assert car.mode_writes == 0 and (car.may_write or car.calendar_writes == 0)
        for e in hass.config_entries.async_entries("arsle"): await hass.config_entries.async_unload(e.entry_id)

@pytest.fixture
async def world(bare):
    await bare.install(); return bare
