"""Start-now state machine. Pure logic: no Home Assistant, no network.

The only command is Renault's "start charging". The car stays in scheduled mode,
so nothing has to be undone. There is no stop command: some models have none that works.
`step` returns True when the command should be sent. The caller must persist the
data first, so a restart can never lose track of a command.
"""

RETRY = 1200      # seconds between attempts
ATTEMPTS = 4
FRESH = 3600
PROGRAM_OFF = "The charging program is off in My Renault. Turn it on"


def log(m, now, text):
    m["log"] = (m.get("log") or [])[-11:] + [[round(now), text]]
    m["last"] = text


def blocked(m, c):
    """Why a start cannot be requested now; None when it can."""
    if not c["vehicle"]:
        return "No unique Renault vehicle"
    if c["connection"] != "Plugged in":
        return "Unplugged" if c["connection"] == "Unplugged" else "Unknown connection"
    if c["soc"] is None or not c["report"]:
        return "Battery report missing"
    if not c["report_valid"]:
        return "Waiting for a battery report after plug-in"
    if c["soc"] >= c["target"]:
        return "Target already reached"
    if c["active"] and c["age"] <= FRESH:
        return "Charging already reported"
    if not c["button"]:
        return "Renault start button unavailable"
    return None


def refuse(m, c, action, testing, program_off, program_end):
    """Why a requested start or vehicle test cannot be done now; None when it can.

    `program_end` is the local time text when a weekly program is active."""
    if testing:
        return "Test mode is on, so nothing is sent"
    if m.get("tx"):
        return "A command is already in progress"
    problem = blocked(m, c)
    if action != "verify":
        return problem
    if program_off:
        return PROGRAM_OFF + " and try again"
    if program_end:
        return f"A weekly program is active until {program_end}, so a start could not be told apart from it. Test after that"
    if problem is None and c["soc"] > 95:
        return "Battery is too full to test. Use 95 % or less"
    if problem == "Target already reached" and c["soc"] <= 95:
        return blocked(m, dict(c, target=101))
    return problem


def decide(m, c, plan, job, testing, proven, events):
    """What to do when no command is in progress. Begins the planned start when it is due.

    `job` identifies one departure, so that each gets at most one planned start."""
    now, reason = c["now"], blocked(m, c)
    if reason:
        decision = reason
    elif plan.get("idle"):
        decision = plan["idle"]
    elif not plan["due"]:
        decision = "Waiting for planned start"
    elif m.get("day") == job:
        decision = "Already handled for this departure"
    elif testing:
        decision = "TEST MODE: would start charging now"
        if m.get("simulated") != job:
            m["simulated"] = job
            log(m, now, decision)
    elif not c["auto"]:
        decision = "A.R.S.L.E. is off. Would start now"
    elif not proven:
        decision = "Run the vehicle test before using A.R.S.L.E."
    else:
        m["day"] = job
        begin(m, c, "auto")
        decision = None
    # A start that is due but cannot be sent must never fail silently.
    if (c["auto"] and not testing and plan["due"] and m.get("day") != job
            and decision not in ("Unplugged", "Charging already reported", "Target already reached")):
        if m.get("due_blocked", [None])[0] != job:
            m["due_blocked"] = [job, now, False]
        elif now-m["due_blocked"][1] >= 900 and not m["due_blocked"][2]:
            m["due_blocked"][2] = True
            events.append(("alert", f"Charging should have started, but: {decision}"))
    elif not plan["due"]:
        m.pop("due_blocked", None)
    return decision


def begin(m, c, purpose):
    """Create a transaction. Nothing is sent until step() returns True."""
    m["tx"] = dict(purpose=purpose, vehicle=c["vehicle"], created=c["now"],
                   attempted=0, attempts=0, state="ready")


def sent(m, now, error=None):
    """Record the outcome of the button press. Accepted is not confirmed."""
    m["tx"]["state"] = "send_error" if error else "accepted"
    log(m, now, f"Start request failed ({error})" if error else "Start accepted by Renault, not confirmed by the car")


def step(m, c, events):
    """Advance a transaction. `events` collects (name, text) for the caller."""
    tx, now = m["tx"], c["now"]

    def finish(text):
        m.pop("tx")
        log(m, now, text)
        return False, text

    if c["vehicle"] and c["vehicle"] != tx["vehicle"]:
        return finish("Vehicle changed. Session closed")
    if tx["purpose"] == "auto" and not c["auto"]:
        return finish("A.R.S.L.E. was turned off. A running charge is not stopped")
    if c["connection"] == "Unplugged":
        if tx["purpose"] == "verify":
            events.append(("verify_failed", "The cable was removed during the test"))
        return finish("Unplugged. Session closed")

    new = tx["attempts"] and c["report"] > tx["first"]
    if new and tx["purpose"] != "verify" and c["soc"] is not None and c["soc"] >= c["target"]:
        return finish(f"Target reported ({c['soc']:g} %). The car may continue until it is unplugged or full")
    if new and c["active"]:
        if tx["state"] != "charging":
            tx["state"] = "charging"
            m["failures"] = 0
            log(m, now, "Charging reported by the car")
        tx["charging_report"] = c["report"]
        if not c["program_active"]:   # otherwise the weekly program may explain it
            events.append(("start_proven", tx["purpose"]))
        if tx["purpose"] == "verify":
            return finish("Start command verified")
        return False, "Charging"
    if tx["state"] == "charging":
        if c["report"] <= tx["charging_report"] or c["active"]:
            return False, "Charging"
        tx["state"] = "stopped"
        log(m, now, "The car stopped charging before the target")
    if tx["attempts"] and now - tx["attempted"] < RETRY:
        return False, "Waiting for the car to report charging"
    if tx["attempts"] >= ATTEMPTS:
        m["failures"] = m.get("failures", 0) + 1
        result = finish(f"Start failed: the car did not confirm after {ATTEMPTS} attempts")
        events.append(("alert", m["last"] + ". Start charging in My Renault or at the car."))
        if tx["purpose"] == "verify":
            events.append(("verify_failed", "The car never reported charging"))
        if m["failures"] >= 3:
            events.append(("auto_off", "Three failed starts in a row"))
        return result
    if c["connection"] != "Plugged in" or not c["button"]:
        return False, "Waiting for Renault connection"
    tx.update(state="sending", attempted=now, attempts=tx["attempts"] + 1)
    tx.setdefault("first", now)
    log(m, now, f"Requesting start (attempt {tx['attempts']})")
    return True, "Requesting charging start"
