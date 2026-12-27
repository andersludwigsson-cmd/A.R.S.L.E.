"""Reach the phones of the administrators through the Home Assistant app."""
import asyncio
import logging

from homeassistant.helpers import entity_registry as er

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
