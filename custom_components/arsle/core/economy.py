"""Conservative estimated home charging ledger, independent of planner writes."""
from datetime import datetime, timedelta, timezone
from math import isfinite


def record(data, *, vehicle, stamp, soc, active, plugged, capacity, loss, price, zone, max_rate=30):
    if not all(isfinite(x) for x in (stamp,soc,capacity,loss)) or not (0 <= soc <= 100 and capacity > 0 and 0 <= loss < 100):
        raise ValueError('Invalid sample')
    old = data.get('sample')
    if old and stamp <= old['stamp']:
        return
    data['sample'] = dict(vehicle=vehicle,stamp=stamp,soc=soc,active=active,plugged=plugged)
    if not old or old['vehicle'] != vehicle or not (old['active'] and old['plugged'] and plugged):
        data.pop('session',None)
        return
    elapsed = stamp-old['stamp']
    delta = soc-old['soc']
    if elapsed > 3600 or delta < 0 or delta > max_rate*elapsed/3600+1:
        data['skipped'] = data.get('skipped',0)+1
        data.pop('session',None)
        return
    if delta > 0:
        session = data.setdefault('session',old['stamp'])
        energy = capacity*delta/100/(1-loss/100)
        # Split estimated energy uniformly across local calendar boundaries.
        start = datetime.fromtimestamp(old['stamp'],timezone.utc)
        end = datetime.fromtimestamp(stamp,timezone.utc)
        while start < end:
            local = start.astimezone(zone)
            boundary = datetime.combine(local.date()+timedelta(days=1),datetime.min.time(),zone).astimezone(timezone.utc)
            stop = min(end,boundary)
            kwh = energy*(stop-start).total_seconds()/elapsed
            rate = price(local.date())
            data.setdefault('entries',[]).append(dict(day=local.date().isoformat(),session=session,kwh=kwh,cost=None if rate is None else kwh*rate))
            start = stop
    if not active:
        data.pop('session',None)


def totals(data, today):
    entries = data.get('entries',[])
    def sum_rows(rows):
        return dict(kwh=sum(r['kwh'] for r in rows),cost=None if any(r['cost'] is None for r in rows) else sum(r['cost'] for r in rows))
    week = today-timedelta(days=today.weekday())
    return {**{key:sum_rows([r for r in entries if start.isoformat() <= r['day'] <= today.isoformat()]) for key,start in [('week',week),('month',today.replace(day=1)),('year',today.replace(month=1,day=1))]},'last':sum_rows([r for r in entries if entries and r['session']==entries[-1]['session']])}


def month_total(data, month):
    if not isinstance(month, str) or len(month) != 7:
        return None
    try:
        date = datetime.strptime(month, '%Y-%m')
    except ValueError:
        return None
    rows = [r for r in data.get('entries', []) if r['day'][:7] == month]
    if not rows or any(r['cost'] is None for r in rows):
        return None
    return sum(r['cost'] for r in rows)


def distance_update(data, today, mileage):
    if mileage is None or not isfinite(mileage) or mileage < 0:
        return
    day = today.isoformat()
    days = data.setdefault('odometer', {})
    row = days.setdefault(day, [mileage, mileage])
    row[1] = mileage


def distance_cost(data, today):
    # Only complete calendar days with continuous observations; no extrapolation.
    start = today.replace(day=1)
    days = data.get('odometer', {})
    keys = [(start+timedelta(days=i)).isoformat() for i in range((today-start).days+1)]
    if len(keys)<2 or any(k not in days for k in keys):
        return None
    readings = [v for k in keys for v in days[k]]
    if any(b<a for a,b in zip(readings,readings[1:])):
        return None
    km = readings[-1]-readings[0]
    cost = month_total(data, today.strftime('%Y-%m'))
    return cost*10/km if km>0 and cost is not None else None
