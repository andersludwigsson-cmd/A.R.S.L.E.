"""Tell the phone about a new version, what is new in it, and install it when the user says so.

Marketplace (or HACS) downloads and installs. This only asks, and presses its install button.
"""
import asyncio
from datetime import timedelta
import logging
import re

from homeassistant.components.update import DATA_COMPONENT
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.loader import async_get_integration
from homeassistant.util import dt

from . import phone
from .const import DOMAIN

_LOG = logging.getLogger(__name__)
INSTALL, RESTART, LATER = "ARSLE_INSTALL", "ARSLE_RESTART", "ARSLE_LATER"
VERSION = re.compile(r"v?\d+\.\d+\.\d+$")
TEXTS = {
    "en": {
        "new": "A.R.S.L.E. {version} is available", "ask": "{notes}\n\nInstall it now?", "no_notes": "See what is new on GitHub.",
        "install": "Install", "later": "Later", "restart": "Restart now",
        "done": "A.R.S.L.E. {version} is installed", "done_ask": "Home Assistant must restart before it is used. Restart now?",
        "busy": "A charging start is in progress. Install it later under Settings.",
        "failed": "The installation failed. Nothing was changed. Try again under Settings."},
    "sv": {
        "new": "A.R.S.L.E. {version} finns", "ask": "{notes}\n\nVill du installera den nu?", "no_notes": "Se vad som är nytt på GitHub.",
        "install": "Installera", "later": "Senare", "restart": "Starta om nu",
        "done": "A.R.S.L.E. {version} är installerad", "done_ask": "Home Assistant måste starta om innan den används. Starta om nu?",
        "busy": "En laddningsstart pågår. Installera senare under Inställningar.",
        "failed": "Installationen misslyckades. Inget har ändrats. Försök igen under Inställningar."}}


def plain(notes: str | None, limit: int = 400) -> str:
    """The newest part of the release notes, without markup."""
    lines = []
    for line in (notes or "").split("\n---")[0].splitlines():
        if line.startswith("# "):
            continue
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"[*_`#]+", "", line).strip()
        if line:
            lines.append("• " + line[2:] if line.startswith("- ") else line)
    text = "\n".join(lines)
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"


class Updates:
    def __init__(self, hass: HomeAssistant, planner) -> None:
        self.hass, self.planner = hass, planner
        self._busy = False

    @callback
    def start(self, entry) -> None:
        entry.async_on_unload(async_track_time_interval(self.hass, self.check, timedelta(hours=1)))
        entry.async_on_unload(self.hass.bus.async_listen("mobile_app_notification_action", self._answer))

    def _text(self, key: str, **facts) -> str:
        return TEXTS["sv" if self.hass.config.language.startswith("sv") else "en"][key].format(**facts)

    async def _entity(self) -> str | None:
        """The update entity that Marketplace or HACS made for this integration."""
        home = (await async_get_integration(self.hass, DOMAIN)).documentation.rstrip("/").lower()
        for entity in er.async_get(self.hass).entities.values():
            if entity.domain == "update" and entity.platform in ("marketplace", "hacs"):
                state = self.hass.states.get(entity.entity_id)
                url = str(state.attributes.get("release_url") or "").lower() if state else ""
                if url == home or url.startswith(home + "/"):
                    return entity.entity_id
        return None

    async def check(self, _now=None) -> None:
        """Ask once per version, in the daytime. Never lets a fault reach the planner."""
        try:
            if not self.planner.is_on("notify") or not 8 <= dt.now().hour < 22:
                return
            entity_id = await self._entity()
            state = self.hass.states.get(entity_id) if entity_id else None
            version = str(state.attributes.get("latest_version") or "") if state else ""
            if not state or state.state != "on" or not VERSION.match(version) or self.planner.data.get("update_told") == version:
                return
            notes = None
            try:
                async with asyncio.timeout(30):
                    notes = await self.hass.data[DATA_COMPONENT].get_entity(entity_id).async_release_notes()
            except Exception as exc:  # noqa: BLE001 - the question can be asked without them
                _LOG.debug("No release notes: %s", type(exc).__name__)
            message = self._text("ask", notes=plain(notes) or self._text("no_notes"))
            if await phone.ask(self.hass, self._text("new", version=version), message,
                               [(INSTALL, self._text("install")), (LATER, self._text("later"))]):
                await self.planner.remember("update_told", version)
        except Exception:
            _LOG.exception("The update check failed; planning continues")

    async def _answer(self, event: Event) -> None:
        """Only administrators may install or restart."""
        action = event.data.get("action")
        if action not in (INSTALL, RESTART) or self._busy:
            return
        user = await self.hass.auth.async_get_user(event.context.user_id or "")
        if not user or not user.is_admin:
            return
        self._busy = True
        try:
            if self.planner.sending:
                await phone.ask(self.hass, "A.R.S.L.E.", self._text("busy"), [])
            elif action == RESTART:
                await self.hass.services.async_call("homeassistant", "restart", context=event.context)
            else:
                await self._install(event)
        finally:
            self._busy = False

    async def _install(self, event: Event) -> None:
        entity_id = await self._entity()
        state = self.hass.states.get(entity_id) if entity_id else None
        if not state or state.state != "on":
            return
        version = state.attributes.get("latest_version")
        try:
            await self.hass.services.async_call("update", "install", {"entity_id": entity_id}, blocking=True, context=event.context)
        except Exception as exc:  # noqa: BLE001 - told to the user
            _LOG.warning("The update could not be installed: %s", exc)
            await phone.ask(self.hass, "A.R.S.L.E.", self._text("failed"), [])
            return
        await phone.ask(self.hass, self._text("done", version=version), self._text("done_ask"),
                        [(RESTART, self._text("restart")), (LATER, self._text("later"))])
