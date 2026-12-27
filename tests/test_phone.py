import pytest
from conftest import SETTINGS
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser, async_mock_service
from test_night import ready

def add_phone(w):
    u=MockUser(name="Eva Test",groups=[],is_owner=True).add_to_hass(w.hass); e=MockConfigEntry(domain="mobile_app",data=dict(user_id=u.id)); e.add_to_hass(w.hass)
    er.async_get(w.hass).async_get_or_create("notify","mobile_app","x",config_entry=e,suggested_object_id="eva"); return async_mock_service(w.hass,"notify","send_message")

async def test_off_until_turned_on(world):
    w=world; calls=add_phone(w); await ready(w,soc=40); await w.to("07:40"); assert not calls

async def test_test_button(world):
    w=world
    with pytest.raises(HomeAssistantError): await w.press("test_notice")
    calls=add_phone(w); await w.press("test_notice"); assert calls[0].data["message"]=="Notifications from A.R.S.L.E. reach this phone."

async def test_reminder_and_report(bare):
    w=bare; w.car.rate=14; await w.install(options={**SETTINGS,"cable_time":"21:00:00"}); calls=add_phone(w); await w.set("notify"); await ready(w,soc=40); assert [c.data["title"] for c in calls]==["The cable is not plugged in"]
    await w.to("07:31"); assert calls[-1].data["title"]=="The car is ready"; m=calls[-1].data["message"]; assert ", done 07:" in m and " kWh for " in m and " EUR" in m; assert len(calls)==2
