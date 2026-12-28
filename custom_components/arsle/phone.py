"""Reach the phones of the administrators through the Home Assistant app."""
import asyncio
import logging

from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify

_LOG = logging.getLogger(__name__)


async def phones(hass):
    """Notify entity and first name for every phone that belongs to an administrator."""
    found = []
    for entity in er.async_get(hass).entities.values():
        if entity.domain != "notify" or entity.platform != "mobile_app" or entity.disabled_by:
            continue
        entry = hass.config_entries.async_get_entry(entity.config_entry_id)
        user = await hass.auth.async_get_user(entry.data.get("user_id") or "") if entry else None
        if user and user.is_admin:
            found.append((entity.entity_id, (user.name or "").split(" ")[0], user.id))
    return found


async def at_home(hass):
    """False when every person with a phone is known to be away, True when somebody is home, otherwise None."""
    users = {user for _, _, user in await phones(hass)}
    states = [s.state for s in hass.states.async_all("person") if s.attributes.get("user_id") in users]
    if "home" in states:
        return True
    return False if states and not {"unknown", "unavailable"} & set(states) else None


async def send(hass, text):
    """`text` is a function from first name to (title, message). Returns how many phones accepted it."""
    sent = 0
    for entity_id, name, _ in await phones(hass):
        title, message = text(name)
        try:
            async with asyncio.timeout(30):
                await hass.services.async_call("notify", "send_message",
                    {"entity_id": entity_id, "title": title, "message": message}, blocking=True)
            sent += 1
        except Exception as exc:  # noqa: BLE001 - a phone that is off must never disturb charging
            _LOG.warning("A phone could not be reached: %s", type(exc).__name__)
    return sent


async def ask(hass, title, message, buttons):
    """A question with buttons, as (action, title). The answer comes as the event mobile_app_notification_action.

    Buttons need the older notify action of each phone. Returns how many phones accepted it."""
    sent = 0
    for entity_id, _, _ in await phones(hass):
        entry = hass.config_entries.async_get_entry(er.async_get(hass).async_get(entity_id).config_entry_id)
        service = "mobile_app_" + slugify(entry.data.get("device_name") or "")
        data = {"actions": [{"action": action, "title": text} for action, text in buttons], "tag": "arsle_question"} if buttons else {}
        try:
            async with asyncio.timeout(30):
                await hass.services.async_call("notify", service, {"title": title, "message": message, "data": data}, blocking=True)
            sent += 1
        except Exception as exc:  # noqa: BLE001
            _LOG.warning("A phone could not be asked: %s", type(exc).__name__)
    return sent
