"""Independent fictional short-session activity. Use existing tape prices as print proxies."""
from datetime import datetime, timedelta, timezone
from typing import Literal

from data.index_chain import Count, Identifier, Instant, Price, Record
from evidence.storage import digest

Scenario = Literal["normal", "surge", "late", "reset"]
Stream = Literal["future", "CE", "PE"]
STREAMS = ("future", "CE", "PE")
STEP = timedelta(seconds=15)
START = datetime(2026, 12, 14, 5, 5, tzinfo=timezone.utc)
PRIOR = datetime(2026, 12, 11, 10, tzinfo=timezone.utc)
DATES = tuple(START-timedelta(days=n) for n in range(14,0,-1) if (START-timedelta(days=n)).weekday()<5)


class Reference(Record):
    as_of: Instant
    high: Price
    low: Price
    close: Price


class Print(Record):
    event: Instant
    received: Instant
    price: Price
    counter: Count
    oi: Count


class History(Record):
    start: Instant
    available: Instant
    lots: tuple[Count, ...]


class Activity(Record):
    contract: Identifier
    stream: Stream
    expiry: Instant
    initial_oi: Count
    prior: tuple[History, ...]
    points: tuple[Print | None, ...]


class Inputs(Record):
    start: Instant
    spot: Reference
    future: Reference
    series: tuple[Activity,Activity,Activity]


def number(contract, day, index):
    return int(digest(["activity-v1",contract,day.date().isoformat(),index])[:8],16)


def lots(value, i):
    return 8+value%13+abs(i//4-30)//6


def generate(start, samples, names, expiries, scenario: Scenario):
    if (start!=START or scenario not in ("normal","late","surge","reset")
            or not 0<len(samples)<=240 or len(samples)%4 or len(set(names))!=3):
        raise ValueError("Invalid activity selection")
    result = []
    for stream, contract, expiry, initial in zip(STREAMS,names,expiries,(90000,60000,62000),strict=True):
        if expiry<=start+timedelta(seconds=15*len(samples)):
            raise ValueError("Expired instrument")
        prior = []
        for day in DATES:
            volumes = [lots(number(contract,day,i),i) for i in range(len(samples))]
            prior.append(History(start=day,available=day+timedelta(hours=1),
                                 lots=tuple(sum(volumes[k:k+4]) for k in range(0,len(volumes),4))))
        points = []
        oi, counter = initial, 0
        for i,sample in enumerate(samples):
            if sample.event!=start+i*STEP:
                raise ValueError("Misaligned activity clock")
            mark = getattr(sample,stream)
            event = sample.event
            deadline = start+(i//4+1)*4*STEP
            if mark.received<event:
                raise ValueError("Premature print")
            observed = mark.received+timedelta(milliseconds=40)
            u = number(contract,start,i)
            volume = lots(u,i)
            if scenario=="surge" and stream!="PE" and i//4==29:
                volume *= 8
            if scenario=="reset" and stream=="future" and i==67:
                counter = 0
            counter += volume
            oi += (u//13)%(2*volume+1)-volume
            if (scenario=="late" and stream=="future" and i==67) or observed>deadline:
                points.append(None)
            else:
                points.append(Print(event=event,received=observed,price=mark.value,counter=counter,oi=oi))
        result.append(Activity(contract=contract,stream=stream,expiry=expiry,initial_oi=initial,
                               prior=tuple(prior),points=tuple(points)))
    # Explicit previous-session assumptions, independent of all current prices.
    return Inputs(start=start,spot=Reference(as_of=PRIOR,high=25070.,low=24870.,close=24980.),
                  future=Reference(as_of=PRIOR,high=25112.,low=24909.,close=25032.),series=tuple(result))
