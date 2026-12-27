from datetime import timedelta
import pytest
from conftest import SETTINGS
from homeassistant.util import dt
hm=lambda t:dt.as_local(t).strftime("%H:%M")

async def ready(w,soc=50,at="22:30"):
    """Auto on, test passed, plugged in after the daytime program."""
    w.car.soc=soc; w.car.report(dt.utcnow()); await w.run(6); await w.set("automatic")
    await w.to(at); w.car.plug(dt.utcnow(),True)

async def test_full_night(world):
    """Starts in time for the target, with the margin."""
    w=world; await ready(w)
    await w.run(10); assert w.s("decision")=="Waiting for planned start"; assert not w.car.sent
    await w.run(until=lambda:w.car.sent); assert "04:45"<=hm(w.car.sent[0])<="05:01"
    await w.to("07:30"); assert 78<=w.car.soc<=84; w.car.plug(dt.utcnow(),False)
    await w.to("11:55"); assert len(w.car.sent)==1; assert w.on("automatic"); assert w.car.mode=="schedule_mode"

async def test_two_nights(world):
    w=world; await ready(w); w.car.program=(0,0); await w.to("07:30"); w.car.plug(dt.utcnow(),False); w.car.soc=55; await w.to("17:00"); w.car.plug(dt.utcnow(),True)
    await w.to("07:30"); assert len(w.car.sent)==2; assert w.car.soc>=78

async def test_left_plugged_in_is_not_repeated(world):
    w=world; await ready(w); await w.to("11:00"); assert len(w.car.sent)==1; assert w.car.soc>95; assert "Target reported" in w.s("last_event")

async def test_weekly_program_charges_regardless(world):
    """Plugged in at 17:00 the car's own daytime program charges past the target; nothing we send can change that."""
    w=world; await ready(w,at="17:00"); await w.to("22:30"); assert w.car.soc>95; assert not w.car.sent
    await w.to("07:30"); assert not w.car.sent

async def test_vehicle_test_enables_auto(world):
    w=world; w.car.program=(0,0); w.car.soc=60; await w.run(1); w.car.plug(dt.utcnow(),True); await w.run(6)
    await w.entry.runtime_data._read_program(); await w.press("verify"); await w.run(until=lambda:w.on("automatic"),limit=40); await w.run(1)
    assert len(w.car.sent)==1; assert w.s("vehicle_test")=="Passed"; assert "passed" in w.note(); assert not w.data["charge"].get("tx")

async def test_vehicle_test_needs_program_on(world):
    w=world; w.car.program=(0,0); w.car.soc=60; w.car.mode=w.car.seen_mode="always_charging"; w.car.obeys=False; await w.run(1); w.car.plug(dt.utcnow(),True); await w.run(6)
    await w.press("verify"); assert "My Renault" in w.note(); assert not w.car.sent

async def test_warns_when_program_is_off(world):
    w=world; w.car.mode=w.car.seen_mode="always_charging"; await w.set("automatic"); await w.run(9); assert "My Renault" in w.note(); assert "My Renault" in w.s("decision")

async def test_vehicle_test_refused_inside_program(world):
    w=world; w.car.soc=60; await w.run(1); w.car.plugged=True; w.car.obeys=False; w.car.report(dt.utcnow()); await w.run(10)
    await w.press("verify"); assert "weekly program" in w.note(); assert not w.car.sent

@pytest.mark.parametrize("fault",["ignored","no_charge","unplug"])
async def test_vehicle_test_failure_keeps_auto_off(world,fault):
    w=world; w.car.program=(0,0); w.car.soc=60; await w.run(1); w.car.plug(dt.utcnow(),True); await w.run(6); await w.entry.runtime_data._read_program()
    if fault=="ignored": w.car.lost=99
    else: w.car.obeys=False
    await w.press("verify"); await w.run(8)
    if fault=="unplug": w.car.plug(dt.utcnow(),False)
    await w.run(200); assert "Vehicle test failed" in w.note(); assert not w.on("automatic"); assert w.s("vehicle_test")=="Not done"; assert not w.data["charge"].get("tx")

async def test_retries_then_success(world):
    w=world; await ready(w); w.car.rejects=1; w.car.lost=1
    await w.to("08:30"); assert len(w.car.sent)==3; assert w.car.soc>=78
    a=w.car.sent; assert min(a[1]-a[0],a[2]-a[1])>=timedelta(minutes=20)

async def test_three_failed_nights_turn_auto_off(world):
    w=world; await ready(w); w.car.lost=999
    await w.to("09:00"); assert len(w.car.sent)==4; assert w.on("automatic"); assert "Start failed" in w.note()
    w.car.program=(0,0)
    for _ in range(2): await w.to("08:59")
    assert len(w.car.sent)==12; assert not w.on("automatic")

async def test_test_mode_sends_nothing(world):
    w=world; await ready(w); await w.set("test_mode"); await w.run(until=lambda:w.s("decision").startswith("TEST MODE: would start"))
    await w.to("09:00"); await w.press("start"); assert not w.car.sent

async def test_auto_off_sends_nothing(world):
    w=world; await ready(w); await w.set("automatic",False); await w.to("09:00"); assert not w.car.sent


async def test_unplug_during_charge_ends_session(world):
    w=world; await ready(w); await w.run(until=lambda:w.car.charging); await w.run(20); w.car.plug(dt.utcnow(),False); await w.run(135); assert len(w.car.sent)==1; assert not w.data["charge"].get("tx")

async def test_car_stops_early_is_restarted(world):
    w=world; await ready(w,soc=40); await w.run(until=lambda:w.car.charging); await w.run(30); w.car.forced=False; await w.run(40); assert w.car.charging; assert len(w.car.sent)==2

async def test_outage_at_start_recovers(world):
    w=world; await ready(w); await w.to("04:00"); w.car.offline=True; await w.to("05:45"); assert not w.car.charging; assert "No data from Renault" in w.note()
    w.car.offline=False; await w.run(30); assert w.car.charging; assert len(w.car.sent)==1

async def test_higher_target_is_a_new_job(world):
    w=world; await ready(w,soc=78.9); await w.run(5); w.car.soc=80; w.car.report(dt.utcnow()); await w.run(10)
    await w.call("number","set_value",entity_id="number.arsle_target",value=100); await w.to("08:30"); assert w.car.soc>=99



async def test_manual_start(world):
    w=world; w.car.program=(0,0); w.car.soc=40; await w.run(1); w.car.plug(dt.utcnow(),True); await w.run(6)
    await w.press("start"); await w.run(15); assert w.car.charging and len(w.car.sent)==1

async def test_untested_car_sends_nothing(bare):
    w=bare; await w.install(tested=False); await ready(w); await w.to("09:00"); assert not w.car.sent; assert "vehicle test" in w.note()

async def test_learning_and_cost(world):
    w=world; await ready(w,soc=40); await w.to("09:00"); assert w.data["samples"]>=5; assert 11.5<float(w.s("rate"))<13.2
    kwh=float(w.s("energy_last")); assert kwh==pytest.approx((w.car.soc-40)*52*.95/100/.88,rel=.15); assert float(w.s("cost_last"))==pytest.approx(kwh*.3,abs=.02)

async def test_no_price_means_no_cost(bare):
    w=bare; await w.install(options={k:v for k,v in SETTINGS.items() if k!="price"}); await ready(w,soc=40); await w.to("09:00"); assert float(w.s("energy_last"))>0; assert w.s("cost_last")=="unknown"

async def test_away_is_not_counted(world):
    w=world; await w.set("away"); await ready(w,soc=40); await w.to("09:00"); assert float(w.s("energy_last"))==0

async def test_cold_weather_in_fahrenheit(bare):
    w=bare; await w.install(options={**SETTINGS,"weather":"weather.test","cold":50}); mild=float(w.s("rate"))
    w.hass.states.async_set("weather.test","sunny",dict(temperature=32,temperature_unit="°F")); await w.run(1); assert float(w.s("rate"))==pytest.approx(mild/1.5,abs=.02)

@pytest.mark.parametrize("arrived",[True,False])
async def test_restart_during_command(bare,arrived):
    """Home Assistant stopped between saving and sending. The command is followed up, not blindly repeated."""
    w=bare; w.car.program=(0,0); w.car.plug(dt.utcnow(),True); await w.run(10)
    n=dt.utcnow().timestamp()-60
    w.storage["arsle.test"]=dict(version=1,minor_version=1,key="arsle.test",data=dict(proof=1,charge=dict(tx=dict(purpose="manual",vehicle=w.device,created=n,attempted=n,first=n,attempts=1,state="sending"))))
    if arrived: w.car.forced=True
    await w.install(tested=False); await w.run(17); assert not w.car.sent
    await w.run(30); assert w.car.charging; assert len(w.car.sent)==(0 if arrived else 1)

async def test_first_day_from_an_empty_installation(bare):
    """Install, run the vehicle test, unplug, and let the next night run by itself."""
    w=bare; await w.install(tested=False); w.car.program=(0,0); w.car.soc=60; await w.run(1); w.car.plug(dt.utcnow(),True); await w.run(6); await w.entry.runtime_data._read_program()
    await w.press("verify"); await w.run(until=lambda:w.on("automatic"),limit=40); await w.run(20); w.car.plug(dt.utcnow(),False); w.car.soc=45
    await w.to("21:00"); w.car.plug(dt.utcnow(),True); await w.to("07:30"); assert len(w.car.sent)==2; assert w.car.soc>=79

async def test_climate(world):
    """One press is one climate start. It never touches charging, and errors reach whoever pressed."""
    from homeassistant.exceptions import HomeAssistantError
    w=world; await ready(w); await w.run(5); await w.press("climate"); assert w.car.climate==[21]; assert w.s("command")=="None" and not w.car.sent
    await w.set("test_mode")
    with pytest.raises(HomeAssistantError): await w.press("climate")
    await w.set("test_mode",False); w.car.offline=True
    with pytest.raises(HomeAssistantError): await w.press("climate")
    assert w.car.climate==[21]; w.car.offline=False; await w.to("07:30"); assert len(w.car.sent)==1; assert w.car.soc>=78

async def test_weekend_departure(world):
    """Empty means the same time every day; afterwards the next night follows the new time."""
    w=world; assert w.hass.states.get("time.arsle_departure_weekend").state=="07:30:00"
    await w.call("time","set_value",entity_id="time.arsle_departure_weekend",time="10:00:00"); await ready(w); w.car.program=(0,0); await w.run(until=lambda:w.car.sent); assert "07:15"<=hm(w.car.sent[0])<="07:31"
    assert dt.now().weekday()>=5; await w.to("09:55"); assert 78<=w.car.soc<=84; assert w.hass.states.get("time.arsle_departure").state=="07:30:00"

async def test_full_once(world):
    w=world; await w.set("full"); await ready(w); w.car.program=(0,0); await w.to("07:25"); assert w.car.soc>=95 and w.on("full"); await w.to("07:31"); assert not w.on("full")
    w.car.plug(dt.utcnow(),False); w.car.soc=50; await w.to("20:00"); w.car.plug(dt.utcnow(),True); await w.to("07:30"); assert 78<=w.car.soc<=84
