"""Let the car itself start and stop: write tonight's charging time into its program. Pure logic.

Writing the whole week as active changes the times and turns the program on. Seen on a real car,
which keeps one time for all days. The charge mode command had no effect there, so it is not used.

The car holds either tonight's time ("night") or a short time in the middle of the day ("rest").
Writing "rest" also stops a charge that was begun with the start command, which turns the program off.
`choose` says what the car should hold, `step` turns that into at most one call at a time.
"""
LEAD = 1500        # the time must be in place this long before it begins; otherwise the start command is used
WATCH = 1500       # the car must have reported charging this long after the time began
GAP = 300
QUOTA = 960
TRIES = 3
PAUSE = 2700       # between rounds of TRIES writes
SETTLE = 1200      # Home Assistant's own copy of the charge mode may be this old


def slot(utc, minutes):
    return [utc.strftime("%H:%M"), minutes]


def program_on(st, now, mode, tx):
    if tx: return False
    return mode != "always" or now-st.get("confirmed",0) < SETTLE and bool(st.get("held"))


def watched(st, now, job, active, report):
    """'waiting', 'charging', 'done' or 'missed' when the car holds a time for this departure; otherwise None."""
    held = st.get("held") or {}
    if held.get("kind") != "night" or held.get("job") != job: return None
    if active and report >= held["start"]-600: held["seen"] = True
    if held.get("seen"): return "charging" if now < held["end"] else "done"
    return "waiting" if now < held["start"]+WATCH else "missed"


def choose(st, now, f):
    """What the car should hold: 'night', 'rest', or None to leave it alone.

    f: connection, level, target, plan, job, handled, tx, active, on (the program), valid, state (from `watched`)"""
    if f["connection"] == "Unknown" or f["level"] is None: return None
    if f["connection"] == "Unplugged": return "rest"
    if f["level"] >= f["target"]: return "rest"
    if not f["valid"] or f["tx"]: return None
    if f["active"]: return None                       # charging and below the target
    held = st.get("held") or {}
    if f["on"] and f["state"] in ("waiting","charging") and held["start"]-LEAD <= now: return None
    if f["handled"] or f["state"] == "done": return "rest"
    if f["state"] == "missed": return None            # the start command takes over
    plan = f["plan"]
    if plan.get("idle"): return "rest"
    return "night" if plan["start"]-now >= LEAD else None


def drop(st):
    """Give up a write. If it has been sent, nobody knows what the car holds."""
    w = st.pop("write",None)
    if w and w["writes"]: st.pop("held",None)


def want(st, now, kind, wanted, on, job, start=0, end=0):
    """Begin, change or cancel a write so that the car will hold `wanted`."""
    job_now = st.get("write")
    if job_now and [job_now["slot"],job_now["kind"]] != [wanted,kind]:
        drop(st)
        job_now = None
    held = st.get("held") or {}
    if held.get("slot") == wanted and on and not job_now:
        held.update(kind=kind, job=job, start=start, end=end)
        return
    if job_now:
        job_now.update(job=job, start=start, end=end)
        return
    if kind == "night" and held.get("kind") == "night" and held.get("job") == job and on \
            and abs(held["start"]-start) <= 900 and now-st.get("confirmed",0) < 3600:
        return                                        # a quarter of an hour is not worth a write every time
    st["write"] = dict(kind=kind, slot=wanted, job=job, start=start, end=end, phase="write", at=now, writes=0, reads=0, rounds=0)


def step(st, now):
    """The call to make now: ('write', slot), ('check', slot) or None."""
    w = st.get("write")
    return (w["phase"], w["slot"]) if w and now >= w["at"] else None


def answer(st, now, ok, quota=False):
    """Outcome of the call. For a check, `ok` means that the car holds the time and the program is on.
    Returns 'confirmed', 'failed' after each round, or None."""
    w = st["write"]
    st["quota"] = quota
    if quota:
        w["at"] = now+QUOTA
        return None
    if w["phase"] == "write":
        w["writes"] += 1
        if ok:
            w.update(phase="check", at=now+180, reads=0)
            return None
    elif ok:
        st.update(held=dict(kind=w["kind"], slot=w["slot"], job=w["job"], start=w["start"], end=w["end"]), confirmed=now)
        st.pop("write")
        return "confirmed"
    else:
        w["reads"] += 1
        if w["reads"] < TRIES:
            w["at"] = now+GAP
            return None
        w["phase"] = "write"
    if w["writes"] % TRIES:
        w["at"] = now+(0 if w["reads"] else GAP)
        return None
    w.update(at=now+PAUSE, rounds=w["rounds"]+1)
    return "failed"


def lost(st):
    """The start command turns the program off, so the car no longer follows what it holds."""
    st.pop("held",None)
    st.pop("write",None)
