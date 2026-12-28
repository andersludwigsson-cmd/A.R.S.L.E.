"""The question about a new version, with a simulated Marketplace and phone."""
import json
from pathlib import Path
import pytest
from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.core import Context
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockEntityPlatform, MockUser, async_mock_service
HOME=json.loads((Path(__file__).parents[1]/"custom_components/arsle/manifest.json").read_text())["documentation"]
NOTES="# v9.9.9\n\n- Learns *faster*\n- See [the guide](https://x.y)\n\n---\n\n# v9.9.8\n\n- Old news"

class Shop(UpdateEntity):
    _attr_supported_features=UpdateEntityFeature.INSTALL|UpdateEntityFeature.RELEASE_NOTES
    _attr_should_poll=False; _attr_unique_id="1"; entity_id="update.a_r_s_l_e"; fail=False; installs=0
    def __init__(self,latest="v9.9.9"): self._attr_installed_version="v0.6.0"; self._attr_latest_version=latest; self._attr_release_url=f"{HOME}/releases/tag/{latest}"
    async def async_release_notes(self): return NOTES
    async def async_install(self,version,backup,**k):
        if self.fail: raise ValueError("no")
        self.installs+=1; self.by=self._context.user_id; self._attr_installed_version=self._attr_latest_version

async def shop(w,**k):
    h=w.hass; assert await async_setup_component(h,"update",{}); s=Shop(**k)
    e=MockConfigEntry(domain="marketplace"); e.add_to_hass(h); p=MockEntityPlatform(h,domain="update",platform_name="marketplace"); p.config_entry=e
    await p.async_add_entities([s]); await h.async_block_till_done(); assert er.async_get(h).async_get(s.entity_id).platform=="marketplace"; return s

def phone(w,admin=True):
    u=MockUser(name="Eva Test",groups=[],is_owner=admin).add_to_hass(w.hass); e=MockConfigEntry(domain="mobile_app",data=dict(user_id=u.id,device_name="Eva's phone")); e.add_to_hass(w.hass)
    er.async_get(w.hass).async_get_or_create("notify","mobile_app","x",config_entry=e,suggested_object_id="eva"); return u,async_mock_service(w.hass,"notify","mobile_app_eva_s_phone")

async def answer(w,user,action): w.hass.bus.async_fire("mobile_app_notification_action",{"action":action},context=Context(user_id=user.id)); await w.hass.async_block_till_done()

async def test_asks_once_and_installs(world):
    w=world; await w.set("notify"); s=await shop(w); u,calls=phone(w); restarts=async_mock_service(w.hass,"homeassistant","restart")
    await w.run(65); (c,)=calls; assert c.data["title"]=="A.R.S.L.E. v9.9.9 is available"; m=c.data["message"]; assert "• Learns faster" in m and "the guide" in m and "http" not in m and "Old news" not in m and m.endswith("Install it now?")
    assert [a["title"] for a in c.data["data"]["actions"]]==["Install","Later"]; await w.run(180); assert len(calls)==1
    await answer(w,u,"ARSLE_LATER"); assert not s.installs
    await answer(w,u,"ARSLE_INSTALL"); assert s.installs==1 and s.by==u.id; assert "is installed" in calls[-1].data["title"]; assert not restarts
    await answer(w,u,"ARSLE_RESTART"); assert len(restarts)==1

async def test_only_administrators(world):
    w=world; await w.set("notify"); s=await shop(w); phone(w); other=MockUser(name="Guest",groups=[],is_owner=False).add_to_hass(w.hass); await answer(w,other,"ARSLE_INSTALL"); assert not s.installs
    w.hass.bus.async_fire("mobile_app_notification_action",{"action":"ARSLE_INSTALL"}); await w.hass.async_block_till_done(); assert not s.installs

async def test_failure_is_told(world):
    w=world; await w.set("notify"); s=await shop(w); s.fail=True; u,calls=phone(w); await answer(w,u,"ARSLE_INSTALL"); assert "failed" in calls[-1].data["message"] and len(calls)==1

async def test_not_during_a_start(world):
    w=world; await w.set("notify"); s=await shop(w); u,calls=phone(w); w.data.setdefault("charge",{})["tx"]=dict(state="sending"); await answer(w,u,"ARSLE_INSTALL"); assert not s.installs and "in progress" in calls[-1].data["message"]; w.data["charge"].pop("tx")

@pytest.mark.parametrize("latest",["a1b2c3d","v0.6.0"])
async def test_nothing_new(world,latest):
    """A commit without a release is not a version to ask about."""
    w=world; await w.set("notify"); await shop(w,latest=latest); _,calls=phone(w); await w.run(130); assert not calls

async def test_off_without_notifications(world):
    w=world; await shop(w); _,calls=phone(w); await w.run(130); assert not calls

@pytest.mark.parametrize("start_at",["2026-12-26T21:30:00+00:00"])
async def test_not_at_night(world):
    w=world; await w.set("notify"); await shop(w); _,calls=phone(w); await w.to("07:30"); assert not calls; await w.to("09:05"); assert len(calls)==1
