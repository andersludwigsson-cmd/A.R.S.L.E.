import json
from pathlib import Path
from conftest import SETTINGS
from homeassistant.data_entry_flow import FlowResultType as R
ROOT=Path(__file__).parents[1]

async def begin(w): return await w.hass.config_entries.flow.async_init("arsle",context={"source":"user"})

async def test_dialog_starts_empty(bare):
    """Only the currency of Home Assistant itself is suggested. Everything else is up to the user."""
    w=bare; go=w.hass.config_entries.flow.async_configure; r=await begin(w)
    for step,answer in (("user",dict(device_id=w.device)),("car",dict(battery_kwh=52,battery_health=95,charging_power_kw=7.4,charging_loss=12)),("plan",dict(target=80,departure="07:30:00")),("home",dict(currency="EUR")),("choices",dict(own_program=True,notify=True))):
        assert r["type"]==R.FORM and r["step_id"]==step and not r["errors"]
        for key in r["data_schema"].schema:
            assert step=="choices" or not callable(key.default) or str(key.default)=="...",key; assert step!="choices" or key.default() is False
            assert not key.description or key=="currency",key
        r=await go(r["flow_id"],answer)
    assert r["type"]==R.CREATE_ENTRY and r["description"]=="next"; assert r["options"]=={**{k:SETTINGS[k] for k in SETTINGS if k not in("price","margin","cold")}}
    await w.hass.async_block_till_done(); assert not w.on("automatic") and w.on("own_program") and w.on("notify"); assert w.s("vehicle_test")=="Not done"; assert w.s("samples")=="0"
    await w.set("own_program",False); e,=w.hass.config_entries.async_entries("arsle"); assert await w.hass.config_entries.async_reload(e.entry_id); await w.hass.async_block_till_done(); assert not w.on("own_program") and w.on("notify")   # the guide counts only once
    r=await begin(w); r=await go(r["flow_id"],dict(device_id=w.device)); assert r["type"]==R.ABORT and r["reason"]=="already_configured"

async def test_wrong_device(bare):
    from homeassistant.helpers import device_registry as dr
    w=bare; other=dr.async_get(w.hass).async_get_or_create(config_entry_id=w.hass.config_entries.async_entries("renault")[0].entry_id,identifiers={("renault","x")})
    r=await begin(w); r=await w.hass.config_entries.flow.async_configure(r["flow_id"],dict(device_id=other.id)); assert r["errors"]=={"base":"not_electric"}

async def test_without_renault(hass):
    """Shows the way to the sign-in, and says so if it is not finished."""
    r=await hass.config_entries.flow.async_init("arsle",context={"source":"user"}); assert r["step_id"]=="renault" and not r["errors"] and "domain=renault" in r["description_placeholders"]["link"]
    r=await hass.config_entries.flow.async_configure(r["flow_id"],{}); assert r["step_id"]=="renault" and r["errors"]=={"base":"renault_missing"}

async def test_continues_after_sign_in(bare):
    from unittest.mock import patch
    w=bare; f=w.hass.config_entries.flow; real=w.hass.config_entries.async_loaded_entries
    with patch.object(w.hass.config_entries,"async_loaded_entries",lambda d:[] if d=="renault" else real(d)): r=await begin(w); assert r["step_id"]=="renault"
    r=await f.async_configure(r["flow_id"],{}); assert r["step_id"]=="user" and not r["errors"]

async def test_every_text_of_the_guide_exists():
    import re
    t=json.loads((ROOT/"custom_components/arsle/translations/en.json").read_text())["config"]; code=(ROOT/"custom_components/arsle/config_flow.py").read_text()
    for step in set(re.findall(r'step_id="(\w+)"',code))-{"init"}: assert t["step"][step]["title"],step
    for e in ("not_electric","no_start_button","renault_missing"): assert e in code and t["error"][e]
    assert set(t["step"]["choices"]["data"])=={"own_program","notify"} and t["create_entry"]["next"]

async def test_settings_and_entities_agree(world):
    w=world; await w.call("number","set_value",entity_id="number.arsle_target",value=90); await w.call("time","set_value",entity_id="time.arsle_departure",time="06:00:00")
    assert w.entry.options["target"]==90 and w.entry.options["departure"]=="06:00:00"
    r=await w.hass.config_entries.options.async_init("test"); new={**SETTINGS,"target":70,"currency":"USD"}; del new["price"]
    r=await w.hass.config_entries.options.async_configure(r["flow_id"],new); await w.hass.async_block_till_done()
    assert w.hass.states.get("number.arsle_target").state in ("70","70.0"); assert w.hass.states.get("sensor.arsle_cost_week").attributes["unit_of_measurement"]=="USD"; assert "price" not in w.entry.options

async def test_changed_car_values_clear_learning(world):
    w=world; w.data.update(correction=.9,samples=5); await w.run(1); before=w.s("samples")
    w.hass.config_entries.async_update_entry(w.entry,options={**w.entry.options,"battery_health":80}); await w.hass.async_block_till_done(); assert (before,w.s("samples"))==("5","0")

async def test_translations_cover_everything(world):
    from homeassistant.helpers import entity_registry as er
    w=world; t=json.loads((ROOT/"custom_components/arsle/translations/en.json").read_text())["entity"]
    entries=er.async_entries_for_config_entry(er.async_get(w.hass),"test"); assert len(entries)>30
    for e in entries: assert t[e.domain][e.translation_key]["name"],e
    assert {(e.domain,e.translation_key) for e in entries}=={(d,k) for d,x in t.items() for k in x}

async def test_diagnostics_hide_the_car(world):
    from custom_components.arsle.diagnostics import async_get_config_entry_diagnostics as g
    w=world; await w.run(3); text=json.dumps(await g(w.hass,w.entry)); assert w.device not in text and "vf1" not in text.lower()

async def test_restart_and_removal(world):
    w=world; await w.set("automatic"); assert await w.hass.config_entries.async_reload("test"); await w.hass.async_block_till_done(); assert w.on("automatic"); assert w.s("vehicle_test")=="Passed"
    assert "arsle.test" in w.storage; await w.hass.config_entries.async_remove("test"); await w.hass.async_block_till_done(); assert "arsle.test" not in w.storage

async def test_dashboard(world):
    import yaml
    from homeassistant.helpers.template import Template
    w=world; w.car.program=(0,0); w.car.soc=40; await w.run(1); w.car.plug(__import__("homeassistant.util.dt",fromlist=["x"]).utcnow(),True); await w.run(6); await w.press("start"); await w.run(20)
    def walk(x):
        if isinstance(x,dict):
            if "content" in x: text=Template(x["content"],w.hass).async_render(parse_result=False); print(text); assert "unknown" not in text and "arsle_" not in text
            for e in x.get("entities",[]): assert w.hass.states.get(e),e
            for v in x.values(): walk(v)
        elif isinstance(x,list):
            for v in x: walk(v)
    walk(yaml.safe_load((ROOT/"dashboard/arsle.yaml").read_text())); assert w.car.charging
