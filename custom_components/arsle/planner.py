"""Connects the charging logic in `core` to Home Assistant and the Renault integration.

Charging is started with a press on Renault's own start button. The weekly program is only read, unless the
user has turned on "Let the car start and stop by itself"; then `_steer` writes it. The charge mode is never written.
"""
import asyncio
from collections.abc import Callable
from copy import deepcopy
from datetime import timedelta
import logging

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfLength, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt
from homeassistant.util.unit_conversion import DistanceConverter, TemperatureConverter

from . import phone
from .const import BATTERY, BEGIN, CABLE_TIME, CAR, COLD, CURRENCY, DEPARTURE, DOMAIN, HEALTH, LOSS, MARGIN, NEUTRAL, POWER, PRICE, TARGET, WEATHER, WEEKEND
from .core import charge_control as cc, night_program as np, notices
from .core.connection import connection_status, report_valid, update_connection
from .core.economy import distance_cost, distance_update, record, totals
from .core.model import estimate, next_departure, observe, on_day, session
from .core.schedule_read import DAYS, ScheduleReadError, program_status, read_settings, vehicle_of

_LOG = logging.getLogger(__name__)
KEYS = ("battery_level", "battery_last_activity", "plugged_in", "charging", "charge_state",
        "charging_settings_mode", "charge_mode", "mileage", "start_charge", "start_air_conditioner")
CHARGE_TEXT = {
    "not_in_charge": "Not charging", "charge_in_progress": "Charging", "charge_ended": "Finished",
    "waiting_for_a_planned_charge": "Waiting for program", "waiting_for_current_charge": "Waiting for power",
    "energy_flap_opened": "Charge flap open", "charge_error": "Not charging or error"}
MODES = {"scheduled": "scheduled", "schedule_mode": "scheduled", "always": "always", "always_charging": "always"}
MAX_RATE = 100  # percentage points per hour, a limit for faulty reports only


def renault_entities(hass: HomeAssistant, device_id: str) -> dict[str, str]:
    """Entity ids of one car. Unique ids end with the key, whatever the user has renamed."""
    found: dict[str, list[str]] = {}
    for entity in er.async_entries_for_device(er.async_get(hass), device_id):
        if entity.platform != "renault":
            continue
        for key in KEYS:
            if entity.unique_id.lower().endswith("_" + key):
                found.setdefault(key, []).append(entity.entity_id)
                break
    return {key: ids[0] for key, ids in found.items() if len(ids) == 1}


def _store(hass: HomeAssistant, entry: ConfigEntry) -> Store:
    return Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")


async def remove_data(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await _store(hass, entry).async_remove()


class Planner:
    """One car. `state` holds what the sensors show, `data` what must survive a restart."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass, self.entry = hass, entry
        self.state: dict = {}
        self.data: dict = {}
        self._store = _store(hass, entry)
        self._lock = asyncio.Lock()
        self._listeners: list[Callable[[], None]] = []
        self._rows: list = []
        self._watched: list[str] = []
        self._unwatch: Callable[[], None] | None = None
        self._delay: Callable[[], None] | None = None
        self._phoned: dict[str, float] = {}

    # --- Setup

    async def load(self) -> None:
        # The answers from the setup guide count only the first time.
        self.data = await self._store.async_load() or dict(self.entry.data.get(BEGIN) or {})

    def start(self) -> None:
        entry = self.entry
        entry.async_on_unload(entry.add_update_listener(self._options_changed))
        entry.async_on_unload(async_at_started(self.hass, self._started))
        entry.async_on_unload(self._stop)

    async def _started(self, _hass) -> None:
        self.entry.async_on_unload(async_track_time_interval(self.hass, self._tick, timedelta(minutes=1)))
        self.entry.async_on_unload(async_track_time_interval(self.hass, self._read_program, timedelta(hours=1)))
        await self._read_program()
        await self.update()

    @callback
    def _stop(self) -> None:
        for cancel in (self._unwatch, self._delay):
            if cancel:
                cancel()

    async def _tick(self, _now) -> None:
        await self.update()

    async def _after_cable(self, _now) -> None:
        self._delay = None
        await self.update()

    async def _options_changed(self, _hass, _entry) -> None:
        await self.update()

    @callback
    def listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    # --- Settings

    def setting(self, key: str):
        return self.entry.options.get(key, NEUTRAL.get(key))

    def change_setting(self, key: str, value) -> None:
        """Entities and the settings dialog share one place, so they can never disagree."""
        self.hass.config_entries.async_update_entry(self.entry, options={**self.entry.options, key: value})

    @property
    def departure(self) -> tuple[str, str]:
        """Weekdays and weekends. Without a time of their own, weekends follow the weekdays."""
        return self.setting(DEPARTURE), self.setting(WEEKEND) or self.setting(DEPARTURE)

    def is_on(self, key: str) -> bool:
        return bool(self.data.get(key))

    @property
    def sending(self) -> bool:
        return bool(self.data.get("charge", {}).get("tx"))

    async def remember(self, key: str, value) -> None:
        async with self._lock:
            self.data[key] = value
            await self._store.async_save(self.data)

    async def turn(self, key: str, on: bool) -> None:
        async with self._lock:
            self.data[key] = on
            await self._store.async_save(self.data)
        await self.update()

    # --- Reading the car

    def _value(self, entity_id: str | None):
        state = self.hass.states.get(entity_id) if entity_id else None
        return state.state if state and state.state not in ("unknown", "unavailable") else None

    def _number(self, entity_id: str | None) -> float | None:
        try:
            return float(self._value(entity_id))
        except (TypeError, ValueError):
            return None

    def _mode(self, ids: dict) -> str | None:
        """scheduled, always, conflict or None when the car does not tell."""
        modes = {MODES.get(value, value) for key in ("charging_settings_mode", "charge_mode")
                 if (value := self._value(ids.get(key)))}
        return "conflict" if len(modes) > 1 else next(iter(modes), None)

    def _outside(self) -> float | None:
        state = self.hass.states.get(self.setting(WEATHER) or "")
        if not state or not 0 <= (dt.utcnow() - state.last_reported).total_seconds() < 10800:
            return None
        try:
            celsius = TemperatureConverter.convert(
                float(state.attributes["temperature"]), state.attributes["temperature_unit"], UnitOfTemperature.CELSIUS)
        except (KeyError, TypeError, ValueError):
            return None
        return celsius if -70 <= celsius <= 65 else None

    def _mileage(self, entity_id: str | None) -> float | None:
        value = self._number(entity_id)
        if value is None:
            return None
        unit = self.hass.states.get(entity_id).attributes.get("unit_of_measurement")
        if unit not in DistanceConverter.VALID_UNITS:
            return None
        return DistanceConverter.convert(value, unit, UnitOfLength.KILOMETERS)

    async def _read_program(self, _now=None) -> None:
        """Read the weekly program that is stored in the car. Not every model offers it."""
        try:
            device = dr.async_get(self.hass).async_get(self.entry.data[CAR])
            self._rows = await read_settings(self.hass.config_entries.async_loaded_entries("renault"), device)
        except Exception as exc:  # noqa: BLE001 - the plan works without it
            self._rows = []
            _LOG.debug("The weekly program could not be read: %s", type(exc).__name__)

    @callback
    def _watch(self, entity_id: str | None) -> None:
        """React to the cable at once. One Renault report updates several entities in turn,
        so wait until all are written; otherwise a new plug state meets an old timestamp."""
        wanted = [entity_id] if entity_id else []
        if wanted == self._watched:
            return
        if self._unwatch:
            self._unwatch()
        self._watched = wanted
        self._unwatch = async_track_state_change_event(
            self.hass, wanted, self._soon) if wanted else None

    @callback
    def _soon(self, _event) -> None:
        if self._delay:
            self._delay()
        self._delay = async_call_later(self.hass, 2, self._after_cable)

    # --- One round

    def alert(self, text: str, to_phone: bool = True) -> None:
        persistent_notification.async_create(
            self.hass, text, title="A.R.S.L.E.", notification_id=f"{DOMAIN}_{self.entry.entry_id}")
        now = dt.utcnow().timestamp()
        if to_phone and self.is_on("notify") and now - self._phoned.get(text, 0) >= 21600:  # not over and over
            self._phoned[text] = now
            self._send(lambda name: ("A.R.S.L.E.", text))

    def _send(self, text) -> None:
        self.entry.async_create_background_task(self.hass, phone.send(self.hass, text), "arsle phone")

    def _tell(self, kind: str, **facts) -> None:
        language, day, fun = self.hass.config.language, dt.now().toordinal(), self.is_on("humor")
        self._send(lambda name: notices.write(language, kind, fun, day, name, **facts))

    async def test_notice(self) -> None:
        language, fun = self.hass.config.language, self.is_on("humor")
        if not await phone.phones(self.hass):
            raise HomeAssistantError("No phone found. Open the Home Assistant app on the phone and allow notifications")
        if not await phone.send(self.hass, lambda name: notices.write(language, "test", fun, 0, name)):
            raise HomeAssistantError("The phone could not be reached")

    async def _remind(self, now, level, soc, connection, active, target) -> None:
        """Evening reminder and morning report. They only read; a fault here must not stop the planner."""
        try:
            d = self.data
            notices.follow(d, now, level, connection, active, target)
            if not self.is_on("notify"):
                return
            if notices.cable(d, now, self.setting(CABLE_TIME), soc, connection, target, await phone.at_home(self.hass)):
                self._tell("cable", soc=round(soc))
            if report := notices.morning(d, now, on_day(self.departure, now), target, self.is_on("automatic")):
                cost = self.state.get("cost_last") if report["charged"] else None
                reached = report["reached"]
                self._tell(
                    "ready" if report["ready"] else "short", soc=report["soc"], target=report["target"],
                    kwh=self.state.get("energy_last") if report["charged"] else None,
                    cost=f"{cost:.2f} {self.setting(CURRENCY)}" if cost else None,
                    time=dt.as_local(dt.utc_from_timestamp(reached)).strftime("%H:%M") if reached else None)
        except Exception:
            _LOG.exception("Reminders failed; planning continues")

    async def update(self, action: str | None = None) -> None:
        async with self._lock:
            before = deepcopy(self.data)
            try:
                await self._run(action)
            except Exception:
                _LOG.exception("The planner failed")
                self.state["decision"] = "Internal error. See the Home Assistant log"
                self.alert("Internal error. Check that the car is charging.")
            finally:
                if self.data != before:
                    await self._store.async_save(self.data)
        for listener in list(self._listeners):
            listener()

    async def _run(self, action: str | None) -> None:
        d, out = self.data, self.state
        now = dt.now()
        n = now.timestamp()
        if action == "reset":
            for key in ("correction", "samples", "measured", "last"):
                d.pop(key, None)
        car = self.entry.data[CAR]
        ids = renault_entities(self.hass, car)
        self._watch(ids.get("plugged_in"))

        # The latest report from the car.
        soc = self._number(ids.get("battery_level"))
        if soc is not None and not 0 <= soc <= 100:
            soc = None
        stamp = dt.parse_datetime(self._value(ids.get("battery_last_activity")) or "")
        t = stamp.timestamp() if stamp and stamp.tzinfo else 0
        age = n - t
        connection = connection_status([self._value(ids["plugged_in"])] if "plugged_in" in ids else [])
        update_connection(d, connection, t)
        plugged = connection == "Plugged in"
        charge_state = self._value(ids.get("charge_state"))
        active = plugged and charge_state == "charge_in_progress" and self._value(ids.get("charging")) != "off"
        mode = self._mode(ids)

        # Expected speed: what the charger gives, corrected by what has been measured.
        capacity = self.setting(BATTERY) * self.setting(HEALTH) / 100
        base = self.setting(POWER) * (100 - self.setting(LOSS)) / capacity
        outside = self._outside()
        cold = 1 if outside is None else 1 + self.setting(COLD) / 100 * max(0, min(1, (10 - outside) / 10))
        if d.get("base") != base:
            for key in ("correction", "samples", "measured", "last"):
                d.pop(key, None)
            d["base"] = base
        fresh = soc is not None and 0 <= age <= 3600 and t >= d.get("last", [0])[0]
        known = fresh and connection != "Unknown" and bool(charge_state)
        if known:
            observe(d, t, soc, active, plugged, base, cold, True)
        rate = base * d.get("correction", 1) / cold
        departure = self.departure
        # Full charge is for one departure only, and is switched off at the end of the run that passes it.
        if self.is_on("full"):
            d.setdefault("full_until", next_departure(now, departure))
        else:
            d.pop("full_until", None)
        target = 100 if self.is_on("full") else self.setting(TARGET)
        estimated, confidence = estimate(soc, age, active, rate) if fresh else (None, "Missing or stale")
        self._economy(car, t, soc, active, plugged, known, capacity, self._mileage(ids.get("mileage")), now)

        left = max(0, (target - estimated) * 60 / rate) if active and estimated is not None else None
        eta = now + timedelta(minutes=round(left)) if left is not None else None
        out.update(
            connection=connection, charge_state=CHARGE_TEXT.get(charge_state, charge_state),
            battery=estimated if estimated is not None else soc, reported=soc, confidence=confidence,
            report_time=stamp if t else None, rate=round(rate, 2), samples=d.get("samples", 0), eta=eta,
            capacity=round(capacity, 2), outside=outside, mode=mode)

        # Start control.
        m = d.setdefault("charge", {})
        program_end, program_next = program_status(self._rows, dt.utcnow())
        button = ids.get("start_charge")
        press = self.hass.states.get(button) if button else None
        c = dict(now=n, vehicle=car, connection=connection, report=t, soc=soc, age=age, active=active,
                 report_valid=report_valid(d, t) and age >= -300,
                 button=bool(press and press.state != "unavailable"), target=target,
                 program_active=program_end is not None, auto=self.is_on("automatic"))
        if connection == "Unplugged":
            m.pop("day", None)
        plan = session(now, d.get("connected"), soc, target, rate, "Departure", departure, "00:00",
                       self.setting(MARGIN), 0, "Nearest quarter") if soc is not None else dict(idle="Waiting for data", due=False)
        # A changed target or departure is a new job; otherwise one start per departure.
        job = f"{plan.get('day')}|{target}|{departure}"
        testing = self.is_on("test_mode")
        program_off = mode == "always"
        decision = None

        if action in ("start", "verify"):
            until = dt.as_local(program_end).strftime("%H:%M") if program_end else None
            if problem := cc.refuse(m, c, action, testing, program_off, until):
                cc.log(m, n, "Nothing sent. " + problem)
                self.alert(m["last"], False)
            else:
                if action == "verify":
                    d.pop("proof", None)
                    d["automatic"] = c["auto"] = False
                cc.begin(m, c, "verify" if action == "verify" else "manual")

        # The car's own program first, when the user wants that. The start command is the reserve.
        # A car with several programs is left alone. Remembered, so that a failed reading changes nothing at night.
        st = d.setdefault("own", {})
        if self._rows:
            st["single"] = len({row["program"] for row in self._rows}) == 1
        single = st.get("single")
        steers = self.is_on("own_program") and self.is_on("automatic") and bool(d.get("proof")) and not testing and bool(single)
        level = estimated if estimated is not None else soc if soc is None or not active else min(100, soc + rate * max(0, age) / 3600)
        state = np.watched(st, n, job, active, t) if steers else None
        if state == "done":
            m["day"] = job  # the car did its charge; a few percent short is not a reason to start again
        if steers:
            await self._steer(st, m, n, dict(
                connection=connection, level=level, target=target, plan=plan, job=job, handled=m.get("day") == job,
                tx=bool(m.get("tx")), active=active, on=np.program_on(st, n, mode, m.get("tx")), valid=c["report_valid"], state=state))
        if state == "missed" and not m.get("tx") and st.get("told_missed") != job:
            st["told_missed"] = job
            cc.log(m, n, "The car did not start by itself. Using the start command")

        held = st.get("held") or {}
        if not m.get("tx") and state in ("waiting", "charging") and held and soc is not None and level < target:
            decision = f"The car {'charges' if state == 'charging' else 'will charge'} by itself {self._span(held)}"
        elif not m.get("tx") and state == "done":
            decision = "Charged by the car's own program"
        elif not m.get("tx"):
            events: list = []
            decision = cc.decide(m, c, plan, job, testing, bool(d.get("proof")), events)
            for _, text in events:
                self.alert(text)

        # Lost contact with Renault while the car should be plugged in.
        if soc is None and c["auto"] and d.get("connected"):
            lost = m.setdefault("lost", [n, False])
            if n - lost[0] >= 3600 and not lost[1]:
                lost[1] = True
                self.alert("No data from Renault for an hour. Charging cannot be started until contact returns.")
        elif soc is not None:
            m.pop("lost", None)

        # Ask once for newer data shortly before a planned start.
        if (c["auto"] and plugged and not m.get("tx") and plan.get("start") and plan["start"] - 900 <= n
                and m.get("day") != job and age > 1800 and m.get("polled") != job):
            m["polled"] = job
            self._poll(ids.get("battery_level"), ids.get("charge_mode"))

        if m.get("tx"):
            if testing:
                decision = "TEST MODE: command paused"
            else:
                events = []
                go, decision = cc.step(m, c, events)
                for name, text in events:
                    self._event(name, text, n)
                if go:
                    await self._store.async_save(d)  # Never send a command that is not on disk.
                    error = await self._press(button) if self._value(ids["plugged_in"]) == "on" else "cable state changed"
                    cc.sent(m, dt.now().timestamp(), error)
                    np.lost(st)
                    m["poll"] = 0
                    await self._store.async_save(d)
                elif m.get("tx") and m["tx"]["attempts"] and m["tx"]["state"] != "charging":
                    # Ask for a report after 3, 10 and 19 minutes; Renault limits the number of calls.
                    polls = sum(n - m["tx"]["attempted"] >= x for x in (180, 600, 1140))
                    if polls > m.get("poll", 0):
                        m["poll"] = polls
                        self._poll(ids.get("battery_level"))

        await self._remind(now, estimated if estimated is not None else soc, soc, connection, active, target)
        if d.get("full_until") and n >= d["full_until"]:
            d.pop("full_until")
            d["full"] = False

        # Without the program, the car charges as soon as it is plugged in and nothing can delay it.
        warn = program_off and self.is_on("automatic") and not steers
        if warn and not m.get("mode_warned"):
            self.alert(cc.PROGRAM_OFF + ", or the car charges as soon as it is plugged in.")
        m["mode_warned"] = warn
        if program_off and not steers and not m.get("tx"):
            decision = cc.PROGRAM_OFF

        idle = plan.get("idle")
        moment = dt.utc_from_timestamp
        write, held = st.get("write"), st.get("held")
        own = ("Off" if not self.is_on("own_program") else "Not available for this car" if single is False
               else "Waiting" if not steers or not (write or held) else ("Setting " if write else "") + self._span(write or held))
        tx = m.get("tx")
        out.update(
            decision=decision or "Working",
            planned_start=None if idle else moment(plan["start"]), planned_end=None if idle else moment(plan["end"]),
            on_time=None if idle else "Too late for departure" if plan["late"] else "Yes",
            command=f"Start · {tx['state']}" if tx else "None", vehicle_test="Passed" if d.get("proof") else "Not done",
            last_event=m.get("last", "No commands yet"),
            log=[{"time": moment(x).isoformat(), "text": y} for x, y in reversed(m.get("log", []))],
            program="Not available" if not self._rows else "Active now" if program_end else "Not active",
            program_next=program_next, car_program=own)

    @staticmethod
    def _span(x: dict) -> str:
        clock = lambda stamp: dt.as_local(dt.utc_from_timestamp(stamp)).strftime("%H:%M")
        return "12:00, resting" if x["kind"] == "rest" else f"{clock(x['start'])}–{clock(x['end'])}"

    async def _steer(self, st: dict, m: dict, n: float, f: dict) -> None:
        """Keep the right time in the car's own program. At most one step per minute."""
        kind = np.choose(st, n, f)
        if kind == "night":
            start, minutes = f["plan"]["start"], f["plan"]["mins"]
            np.want(st, n, kind, np.slot(dt.utc_from_timestamp(start), minutes), f["on"], f["job"], start, start + minutes * 60)
        elif kind == "rest":
            midday = dt.now().replace(hour=12, minute=0, second=0, microsecond=0)
            if f["connection"] == "Plugged in" and f["active"]:
                if not f["on"] and (st.get("write") or {}).get("kind") != "rest":
                    cc.log(m, n, f"About {f['level']:.0f} %. Turning the program on to stop")
                m["day"] = f["job"]  # one charge per departure, also when it was started by hand
                m.pop("tx", None)  # nothing may start it again
            np.want(st, n, kind, np.slot(dt.as_utc(midday), 15), f["on"], f["job"])
        else:
            np.drop(st)
        if call := np.step(st, n):
            await self._store.async_save(self.data)
            ok = quota = False
            try:
                async with asyncio.timeout(60):
                    ok = await self._program_call(*call)
            except Exception as exc:  # noqa: BLE001 - tried again later, with the start command as reserve
                cause = exc.__cause__ if isinstance(exc, (HomeAssistantError, ScheduleReadError)) and exc.__cause__ else exc
                quota = type(cause).__name__ == "QuotaLimitException"
                _LOG.warning("The program in the car, %s: %s", call[0], type(cause).__name__)
            w = dict(st["write"])
            result = np.answer(st, n, ok, quota)
            if result == "confirmed":
                cc.log(m, n, f"The car holds {self._span(w)}, attempt {w['writes']}")
            elif result == "failed":
                cc.log(m, n, f"The car did not take {self._span(w)}")
                if w["kind"] == "night" and st.get("told_night") != w["job"]:
                    st["told_night"] = w["job"]
                    self.alert("The charging time could not be set in the car yet. It will be tried again, and otherwise charging is started from here.")
                elif w["kind"] == "rest" and f["active"] and f["connection"] == "Plugged in":
                    self.alert(f"Charging could not be stopped at {f['target']:.0f} %. Turn on the charging program in My Renault, or unplug.")
        w, now = st.get("write"), dt.now()
        if (w and w["rounds"] and not f["on"] and f["connection"] == "Unplugged" and now.hour >= 9
                and st.get("reminded") != now.date().isoformat()):
            st["reminded"] = now.date().isoformat()
            self.alert("The charging program is off. Turn it on in My Renault before you plug in, or the car charges at once.")

    async def _program_call(self, name: str, slot: list) -> bool:
        """Write one time for the whole week, or check that the car holds it and that the program is on."""
        device = dr.async_get(self.hass).async_get(self.entry.data[CAR])
        entries = self.hass.config_entries.async_loaded_entries("renault")
        vehicle = vehicle_of(entries, device)
        if name == "write":
            from renault_api.kamereon.helpers import create_charge_schedule  # comes with the Renault integration
            week = {day: {"startTime": f"T{slot[0]}Z", "duration": slot[1]} for day in DAYS}
            await vehicle.set_charge_schedules([create_charge_schedule({"id": 1, "activated": True, **week})])
            return True
        rows = await read_settings(entries, device)
        if len(rows) != 7 or any([row["start"], row["duration"]] != slot or not row["active"] for row in rows):
            return False
        return (await vehicle.get_charge_mode()).chargeMode in ("schedule_mode", "scheduled")

    def _event(self, name: str, text: str, n: float) -> None:
        d = self.data
        if name == "alert":
            self.alert(text)
        elif name == "auto_off":
            d["automatic"] = False
            self.alert(text + ". Automatic charging has been turned off.")
        elif name == "verify_failed":
            d.pop("proof", None)
            self.alert(f"Vehicle test failed. {text}. Automatic charging stays off.")
        elif name == "start_proven":
            d["proof"] = n
            if text == "verify":
                d["automatic"] = True
                self.alert("Vehicle test passed. Automatic charging is now on." + (
                    " Charging stops at the target." if self.is_on("own_program") else " The car keeps charging until it is unplugged or full."))

    def _poll(self, *entities: str | None) -> None:
        async def poll() -> None:
            try:
                async with asyncio.timeout(60):
                    await self.hass.services.async_call(
                        "homeassistant", "update_entity", {"entity_id": [e for e in entities if e]}, blocking=True)
            except Exception as exc:  # noqa: BLE001 - only a request for fresher data
                _LOG.warning("Renault refresh failed: %s", type(exc).__name__)
        self.entry.async_create_background_task(self.hass, poll(), "arsle poll")

    async def _press(self, button: str) -> str | None:
        try:
            async with asyncio.timeout(60):
                await self.hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
        except Exception as exc:
            _LOG.exception("The start request failed")
            return type(exc).__name__
        return None

    async def climate(self) -> None:
        """Press Renault's own climate button. Independent of charging. Errors reach whoever pressed."""
        button = renault_entities(self.hass, self.entry.data[CAR]).get("start_air_conditioner")
        if self.is_on("test_mode"):
            raise HomeAssistantError("Test mode is on, so nothing is sent")
        state = self.hass.states.get(button) if button else None
        if not state or state.state == "unavailable":
            raise HomeAssistantError("Renault's climate button is unavailable")
        async with asyncio.timeout(60):
            await self.hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)

    def _economy(self, car, t, soc, active, plugged, known, capacity, mileage, now) -> None:
        """Estimated energy and cost at home. Never affects charging."""
        try:
            ledger = self.data.setdefault("economy", {})
            price = self.setting(PRICE) or None
            if self.is_on("away") or not known:
                ledger.pop("sample", None)
                ledger.pop("session", None)
            else:
                record(ledger, vehicle=car, stamp=t, soc=soc, active=active, plugged=plugged, capacity=capacity,
                       loss=self.setting(LOSS), price=lambda _day: price, zone=dt.get_default_time_zone(), max_rate=MAX_RATE)
            today = now.date()
            distance_update(ledger, today, mileage)
            # Only this year is shown, so older details need not be kept for ever.
            ledger["entries"] = [r for r in ledger.get("entries", []) if r["day"] >= f"{today.year - 1}"]
            ledger["odometer"] = {k: v for k, v in ledger.get("odometer", {}).items() if k[:7] == today.isoformat()[:7]}
            for period, row in totals(ledger, today).items():
                self.state[f"energy_{period}"] = round(row["kwh"], 2)
                self.state[f"cost_{period}"] = None if row["cost"] is None else round(row["cost"], 2)
            per_10_km = distance_cost(ledger, today)
            self.state["cost_per_100_km"] = None if per_10_km is None else round(per_10_km * 10, 2)
        except Exception:
            _LOG.exception("The cost estimate failed; planning continues")
