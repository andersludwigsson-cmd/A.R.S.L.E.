"""Pure read-only decoder for Renault KCA calendar responses."""
from datetime import timedelta

DAYS = ('monday','tuesday','wednesday','thursday','friday','saturday','sunday')

def decode(response):
    if not isinstance(response, dict):
        raise ValueError('Invalid response')
    calendar = response.get('calendar')
    if not isinstance(calendar, dict) or set(calendar) != set(DAYS):
        raise ValueError('Incomplete or unsupported calendar')
    result = []
    for day in DAYS:
        slots = calendar[day]
        if not isinstance(slots, list):
            raise ValueError('Invalid day')
        for slot in slots:
            if not isinstance(slot, dict):
                raise ValueError('Invalid slot')
            start, duration, active = (slot.get(k) for k in ('startTime','duration','activationState'))
            if not isinstance(start,str) or len(start)!=4 or not start.isascii() or not start.isdigit() or int(start[:2])>23 or int(start[2:])>59:
                raise ValueError('Invalid start time')
            if type(duration) is not int or not 0 <= duration <= 1440 or type(active) is not bool or (active and duration == 0):
                raise ValueError('Invalid duration or activation')
            result.append((day, start[:2]+':'+start[2:], duration, active))
    return result

def next_start(rows, now):
    """Calendar-clock candidate only; caller must verify timezone and mode."""
    candidates=[]
    for day, start, duration, active in rows:
        if not active: continue
        h,m=map(int,start.split(':'))
        candidate=(now+timedelta(days=(DAYS.index(day)-now.weekday())%7)).replace(hour=h,minute=m,second=0,microsecond=0)
        if candidate < now: candidate+=timedelta(days=7)
        candidates.append(candidate)
    return min(candidates,default=None)

def decode_settings(settings):
    """Normalize typed charging-settings without modifying the source object."""
    schedules = settings.schedules
    if not isinstance(schedules, list):
        raise ValueError('Missing schedules')
    rows, ids = [], set()
    for schedule in schedules:
        sid, active = schedule.id, schedule.activated
        if type(sid) is not int or sid < 0 or sid in ids or type(active) is not bool:
            raise ValueError('Invalid schedule identity')
        ids.add(sid)
        for day in DAYS:
            slot = getattr(schedule, day)
            if slot is None:
                continue
            calendar = {d: [] for d in DAYS}
            start = slot.startTime
            if isinstance(start, str) and len(start) == 7 and start.startswith("T") and start.endswith("Z") and start[3] == ":":
                start = start[1:3] + start[4:6]
            calendar[day] = [dict(startTime=start, duration=slot.duration, activationState=active)]
            rows.extend(dict(program=sid, day=d, start=s, duration=m, active=a) for d,s,m,a in decode({'calendar':calendar}))
    return rows

def vehicle_of(entries, device):
    """Resolve exactly one matching loaded Renault proxy."""
    entry_ids = {device.config_entry_id} if hasattr(device, "config_entry_id") else device.config_entries
    matches = [proxy for entry in entries if entry.entry_id in entry_ids
               for vin, proxy in entry.runtime_data.vehicles.items()
               if ('renault', vin) in device.identifiers]
    if len(matches) != 1:
        raise ValueError('Ambiguous or missing vehicle')
    return matches[0]._vehicle


async def read_settings(entries, device):
    """Read the calendar; never write."""
    import asyncio
    vehicle = vehicle_of(entries, device)
    async with asyncio.timeout(20):
        try:
            # charge-schedule is the documented endpoint for early models;
            # charging-settings is undocumented there and wastes API quota.
            try:
                settings = await vehicle.get_charge_schedule()
            except Exception:
                reader = getattr(vehicle, "get_charging_settings", None)
                if not callable(reader):
                    raise
                settings = await reader()
        except Exception as exc:
            raise ScheduleReadError("charge-schedule request failed", type(exc).__name__) from exc
    if hasattr(settings, "schedules"):
        return decode_settings(settings)
    if isinstance(settings, dict) and "schedules" in settings:
        from types import SimpleNamespace
        schedules = settings["schedules"]
        if not isinstance(schedules, list):
            raise ValueError("Invalid schedules")
        normalized = []
        for item in schedules:
            if not isinstance(item, dict) or not {"id", "activated", *DAYS} <= item.keys():
                raise ValueError("Incomplete identified schedule")
            normalized.append(SimpleNamespace(id=item["id"], activated=item["activated"], **{
                day: None if item[day] is None else SimpleNamespace(**item[day]) for day in DAYS}))
        return decode_settings(SimpleNamespace(schedules=normalized))
    return [dict(program="Legacy", day=d, start=s, duration=m, active=a)
            for d,s,m,a in decode(settings)]


class ScheduleReadError(Exception):
    def __init__(self, stage, cause_type):
        super().__init__(stage)
        self.stage = stage
        self.cause_type = cause_type


def local_occurrences(rows, now, zone):
    """Project UTC calendar slots onto dated local times; read-only."""
    from datetime import datetime, timezone
    if now.tzinfo is None:
        raise ValueError("Timezone required")
    utc = now.astimezone(timezone.utc)
    result = []
    for offset in range(8):
        date = utc.date() + timedelta(days=offset)
        for row in rows:
            if row['day'] != DAYS[date.weekday()]:
                continue
            h, m = map(int, row['start'].split(':'))
            start = datetime(date.year, date.month, date.day, h, m, tzinfo=timezone.utc)
            end = start + timedelta(minutes=row['duration'])
            result.append(dict(row, start_at=start.isoformat(), end_at=end.isoformat(),
                               local_start=start.astimezone(zone).isoformat(),
                               local_end=end.astimezone(zone).isoformat()))
    return sorted(result, key=lambda row: row['start_at'])


def program_status(rows, now):
    """(end of the program active now or None, next start or None) as UTC datetimes."""
    from datetime import datetime, timezone
    slots = [(datetime.fromisoformat(r['start_at']), datetime.fromisoformat(r['end_at']))
             for r in local_occurrences(rows, now-timedelta(days=1), timezone.utc) if r['active']]
    return (max((e for s,e in slots if s <= now < e), default=None),
            min((s for s,e in slots if s > now), default=None))
