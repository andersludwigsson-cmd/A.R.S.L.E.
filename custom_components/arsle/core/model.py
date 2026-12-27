from datetime import datetime
from math import floor,ceil

def observe(d,t,soc,active,plug,base,cold,learn):
    prev=d.get("last")
    if prev and t<=prev[0]: return
    if not plug: d.pop("connected",None)
    elif not prev or not prev[3] or "connected" not in d: d["connected"]=t
    if prev and active and plug and prev[2] and prev[3] and learn and soc<=85 and prev[1]>=5:
        seconds=t-prev[0]
        if 1200<=seconds<=3600 and soc-prev[1]>=3 and abs(prev[4]-cold)<0.04 and prev[5]==base:
            measured=(soc-prev[1])*3600/seconds
            ratio=measured*(cold+prev[4])/2/base
            if 0.6<=ratio<=1.35:
                d["correction"]=0.8*d.get("correction",1)+0.2*ratio
                d["samples"]=d.get("samples",0)+1
                d["measured"]=round(measured,2)
    d["last"]=[t,soc,active,plug,cold,base]

def estimate(soc,age,active,rate):
    if age<0 or age>3600: return None,"Stale or invalid report"
    if not active: return (soc if age<=300 else None),"Reported only"
    return min(100,round(soc+rate*age/3600,1)),("Recent report" if age<=300 else "Estimated" if age<=2400 else "Low confidence")

def on_day(dep,day):
    """`dep` is one time for every day, or a pair: weekdays and weekends."""
    return dep if isinstance(dep,str) else dep[day.weekday()>=5]

def next_departure(now,dep):
    """The first departure after now."""
    for i in range(8):
        d=datetime.fromordinal(now.toordinal()+i)
        hour,minute=map(int,on_day(dep,d).split(':')[:2])
        t=datetime(d.year,d.month,d.day,hour,minute,tzinfo=now.tzinfo)
        if t.timestamp()>now.timestamp():return t.timestamp()

def session(now,connected,soc,target,rate,mode,dep,start,margin,wait,rounding):
    """Plan one charge. `due` stays true until departure if the start was missed."""
    if soc>=target:return dict(idle='Target already reached',due=False)
    rate=min(100,max(1,rate))
    q=(target-soc)*4/rate
    count={"Down":floor(q),"Up":ceil(q)}.get(rounding,floor(q+.5))
    if not count:return dict(idle='Rounds to zero minutes',due=False)
    n=now.timestamp()
    def clock(value,days):
        # Wall clock resolved per date, so daylight-saving changes are handled.
        d=datetime.fromordinal(now.toordinal()+days)
        hour,minute=map(int,on_day(value,d).split(':')[:2])
        return datetime(d.year,d.month,d.day,hour,minute,tzinfo=now.tzinfo).timestamp()
    def after(value,t):return next(x for x in (clock(value,i) for i in range(-1,4)) if x>t)
    def quarter(t):return t//900*900
    seconds=count*900
    ready=after(dep,n)
    if mode=='Departure':
        begin=quarter(ready-margin*60-seconds)
        if wait and connected:begin=min(begin,quarter(connected+3600*wait))
    else:
        previous=[x for x in (clock(start,i) for i in (-1,0)) if x<=n][-1]
        begin=previous if n<after(dep,previous) else after(start,n)
        ready=after(dep,begin)
    due=begin<=n
    first=max(begin,n) if due else begin
    end=first+seconds
    a,b=(datetime.fromtimestamp(x,now.tzinfo) for x in (first,end))
    return dict(due=due,start=begin,end=end,mins=count*15,late=end>ready,
                day=datetime.fromtimestamp(ready,now.tzinfo).date().isoformat(),
                text=f"{'Now' if due else format(a,'%a %d %b %H:%M')} · {count*15//60:02}:{count*15%60:02} · ends {b:%a %H:%M}")
