"""The optional setting: the car starts and stops by itself."""
from datetime import timedelta
import pytest
from homeassistant.util import dt
from test_night import hm

async def night(w,soc=50,at="22:30",on=True,**car):
    c=w.car; c.may_write=True; c.start_clears=True; c.program=(0,0); c.soc=soc; c.report(dt.utcnow())
    for k,v in car.items(): setattr(c,k,v)
    c.program=(6*60+30,120); await w.run(6); await w.entry.runtime_data._read_program(); await w.set("automatic"); await w.set("own_program",on); await w.to(at); c.plug(dt.utcnow(),True)

async def test_whole_night_by_itself(world):
    w=world; await night(w); await w.run(15); span=w.s("car_program"); assert span.endswith("–07:15"),span; assert w.s("decision")=="The car will charge by itself "+span
    await w.run(until=lambda:w.car.charging); assert hm(dt.utcnow())[:4]==span[:4]; await w.to("07:29"); assert 76<=w.car.soc<=84 and not w.car.charging and not w.car.sent
    w.car.plug(dt.utcnow(),False); await w.to("11:00"); assert w.car.program==(660,15); assert w.s("car_program")=="12:00, resting"

async def test_home_goes_offline(world):
    w=world; await night(w); await w.run(15); w.car.offline=True; await w.to("07:30"); assert 76<=w.car.soc<=84 and not w.car.sent

async def test_reading_fails_at_night(world):
    """A failed hourly reading must not hand over to the start command."""
    w=world; await night(w); await w.run(15); 
    from custom_components.arsle import planner; real=planner.read_settings
    async def fails(*a): raise ValueError
    planner.read_settings=fails
    try: await w.to("07:30")
    finally: planner.read_settings=real
    assert w.entry.runtime_data._rows==[]; assert not w.car.sent and 76<=w.car.soc<=84

async def test_time_never_taken(world):
    w=world; await night(w,writes_lost=999); await w.run(until=lambda:w.car.sent); assert "could not be set" in w.note(); w.car.writes_lost=0
    await w.to("09:00"); assert len(w.car.sent)==1 and 78<=w.car.soc<=84 and not w.car.charging and w.car.mode=="schedule_mode"

async def test_stop_fails(world):
    w=world; await night(w,writes_lost=999); await w.to("08:20"); assert "could not be stopped" in w.note(); w.car.plug(dt.utcnow(),False); await w.to("10:00"); assert "before you plug in" in w.note()

async def test_car_ignores_the_time(world):
    w=world; await night(w,ignores_program=True); await w.to("08:20"); assert len(w.car.sent)==1; assert 76<=w.car.soc<=84 and not w.car.charging

async def test_quota(world):
    w=world; await night(w,quota=4); await w.to("07:30"); assert 76<=w.car.soc<=84

async def test_off_from_the_beginning(world):
    """Nobody's program is changed unless they ask for it."""
    w=world; assert not w.on("own_program"); await night(w,on=False); await w.to("07:30"); assert not w.car.calendar_writes and len(w.car.sent)==1; assert w.s("car_program")=="Off"

async def test_several_programs_are_left_alone(world):
    from custom_components.arsle import planner
    w=world; real=planner.read_settings
    async def two(*a): rows=await real(*a); return rows+[dict(rows[0],program="2")]
    planner.read_settings=two
    try: await night(w); await w.run(5); assert w.s("car_program")=="Not available for this car"; await w.to("07:30")
    finally: planner.read_settings=real
    assert not w.car.calendar_writes and len(w.car.sent)==1
