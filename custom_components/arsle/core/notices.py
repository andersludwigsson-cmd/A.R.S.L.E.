"""When to remind and what to say. No Home Assistant imports."""
from datetime import datetime, time, timedelta

TEXTS = {
    "en": {
        "cable_title": "The cable is not plugged in",
        "cable": ["The car is at {soc} % and not plugged in."],
        "cable_fun": [
            "{soc} % and no cable. Brave.",
            "The car is hungry: {soc} %. The cable is where it always is.",
            "I can do a lot, but not walk out and plug in the cable. {soc} %.",
            "{name}, the cable. It will not walk there by itself. {soc} %."],
        "ready_title": "The car is ready", "ready": ["{soc} %{done}{used}."],
        "ready_fun": ["{soc} %{done}{used}. You are welcome.", "Did my job while you slept: {soc} %{done}{used}.",
                      "{soc} %{done}{used}. Drive carefully, {name}."],
        "short_title": "Not fully charged", "short": ["Only {soc} % of {target} %. See what happened in A.R.S.L.E."],
        "short_fun": ["Only {soc} % of {target} %. Not my finest night. See what happened in A.R.S.L.E."],
        "done": ", done {time}", "used": ", {kwh} kWh", "paid": " for {cost}",
        "test_title": "It works", "test": ["Notifications from A.R.S.L.E. reach this phone."],
        "test_fun": ["Hello {name}. From now on I know where you are reachable."]},
    "sv": {
        "cable_title": "Kabeln sitter inte i",
        "cable": ["Bilen har {soc} % och är inte inkopplad."],
        "cable_fun": [
            "{soc} % och ingen sladd. Modigt.",
            "Bilen är hungrig: {soc} %. Sladden hänger där den alltid hänger.",
            "Jag kan mycket, men inte gå ut och sätta i sladden. {soc} %.",
            "Sladden, {name}. Den går inte dit själv. {soc} %."],
        "ready_title": "Bilen är redo", "ready": ["{soc} %{done}{used}."],
        "ready_fun": ["{soc} %{done}{used}. Varsågod.", "Skötte jobbet medan du sov: {soc} %{done}{used}.",
                      "{soc} %{done}{used}. Kör försiktigt, {name}."],
        "short_title": "Inte färdigladdad", "short": ["Bara {soc} % av {target} %. Titta i A.R.S.L.E. vad som hände."],
        "short_fun": ["Bara {soc} % av {target} %. Inte min bästa natt. Titta i A.R.S.L.E. vad som hände."],
        "done": ", klar {time}", "used": ", {kwh} kWh", "paid": " för {cost}",
        "test_title": "Det funkar", "test": ["Notiser från A.R.S.L.E. når den här telefonen."],
        "test_fun": ["Hej {name}. Nu vet jag var du går att nå."]}}


def _at(now, clock):
    return datetime.combine(now.date(), time.fromisoformat(clock), now.tzinfo)


def cable(d, now, clock, soc, connection, target, home):
    """True once per evening, when the car should be plugged in but is not.

    From `clock` until midnight, so that whoever comes home later is reminded then.
    `home` is False only when it is known that nobody to remind is at home."""
    day = now.date().isoformat()
    if not clock or now < _at(now, clock) or d.get("cable_day") == day:
        return False
    if soc is None or connection not in ("Plugged in", "Unplugged"):
        return False
    if connection == "Plugged in" or soc >= target:
        d["cable_day"] = day
        return False
    if home is False:
        return False
    d["cable_day"] = day
    return True


def follow(d, now, soc, connection, active, target):
    """Remember what the morning report needs. Writes only when something changes."""
    if soc is None or connection not in ("Plugged in", "Unplugged"):
        return
    night = d.setdefault("night", {})
    stamp = round(now.timestamp())
    if connection == "Unplugged":
        if night and "unplugged" not in night:
            night["unplugged"] = stamp
        return
    if "unplugged" in night:
        night.clear()
    if night.get("level") != round(soc):
        night["level"] = round(soc)
    if active and "start" not in night:
        night["start"] = stamp
    if "start" in night and "reached" not in night and soc >= target:
        night["reached"] = stamp


def morning(d, now, departure, target, automatic):
    """Facts for the report at departure, once per day; None when there is nothing to tell."""
    day, at = now.date().isoformat(), _at(now, departure)
    if not at <= now < at + timedelta(hours=2) or d.get("morning_day") == day:
        return None
    d["morning_day"] = day
    night = d.get("night") or {}
    if not automatic or "level" not in night:
        return None
    if "unplugged" in night and night["unplugged"] < at.timestamp() - 3 * 3600:
        return None
    recent = night.get("start", 0) >= at.timestamp() - 16 * 3600
    return dict(soc=night["level"], target=round(target), ready=night["level"] >= target - 3,  # close enough to leave
                reached=night.get("reached") if recent else None, charged=recent)


def write(language, kind, fun, day, name="", **facts):
    """Title and message. The wording changes from day to day."""
    texts = TEXTS["sv" if (language or "").lower().startswith("sv") else "en"]
    number = lambda x, n: f"{x:.{n}f}".replace(".", "," if texts is TEXTS["sv"] else ".")
    done = texts["done"].format(time=facts["time"]) if facts.get("time") else ""
    used = ""
    if facts.get("kwh"):
        used = texts["used"].format(kwh=number(facts["kwh"], 1))
        if facts.get("cost"):
            used += texts["paid"].format(cost=facts["cost"])
    options = [x for x in texts[kind + ("_fun" if fun else "")] if name or "{name}" not in x] or texts[kind]
    line = options[day % len(options)]
    return texts[kind + "_title"], line.format(name=name, done=done, used=used, soc=facts.get("soc"), target=facts.get("target"))
