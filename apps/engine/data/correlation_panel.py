"""Synthetic synchronized spot history and forward-ATM experiments for one breadth case."""
from datetime import timedelta
from math import exp, fsum
from statistics import NormalDist
from typing import Literal

from pydantic import Field, model_validator

from data.index_chain import Identifier, Instant, Price, Record
from data.index_members import Universe, WINDOW
from data.synthetic_chain import EXPIRIES
from evidence.storage import digest
from qresearch.index_options import european

Stress = Literal["base", "stale", "high_index", "late"]
MINUTE = timedelta(minutes=1)
YEAR = 365*86400
NORMAL = NormalDist()


class Mark(Record):
    event: Instant
    received: Instant
    price: Price


class Clock(Record):
    end: Instant
    values: tuple[Mark | None, ...]


class Asset(Record):
    symbol: Identifier
    sector: Identifier
    weight: float = Field(gt=0,le=1)


class Quote(Record):
    symbol: Identifier
    event: Instant
    received: Instant
    expiry: Instant
    forward: Price
    strike: Price
    bid: float
    ask: float
    size: int = Field(ge=0)


class Book(Record):
    end: Instant
    rate: float = Field(ge=-1,le=1)
    spot: Price
    near: Instant
    far: Instant
    calls: tuple[Quote, ...]


class Panel(Record):
    effective: Instant
    assets: tuple[Asset, ...]
    history: tuple[Clock, ...]
    books: tuple[Book, ...]

    @model_validator(mode="after")
    def align(self):
        names = {a.symbol for a in self.assets}
        if (len(names)!=50 or len(self.assets)!=50 or "INDEX" in names
                or abs(fsum(a.weight for a in self.assets)-1)>1e-12
                or len(self.history)!=26 or len(self.books)!=6):
            raise ValueError("Incomplete weights or clocks")
        for i,clock in enumerate(self.history):
            if clock.end!=self.effective+(i-20)*MINUTE or len(clock.values)!=50:
                raise ValueError("Uneven price history")
            for mark in clock.values:
                if mark and not clock.end-timedelta(seconds=3)<=mark.event<=mark.received<=clock.end:
                    raise ValueError("Ineligible price mark")
        for book,clock in zip(self.books,self.history[20:],strict=True):
            if book.end!=clock.end or book.near!=EXPIRIES["weekly"] or book.far!=EXPIRIES["monthly"]:
                raise ValueError("Unexpected quote clock or expiry")
        return self


def draw(name, minute):
    value = (int(digest(["correlation-panel-v1",name,minute])[:13],16)+.5)/2**52
    return NORMAL.inv_cdf(value)


def spot_history(universe: Universe):
    # The prehistory is an independent scenario around fixed nominal levels, not a
    # backwards fit through later realized returns. Only the last ten minutes use prints.
    fixed = (100,200,400,500,800,1000,1250,2500)
    for minute in range(5,31):
        end = universe.cutoff-(30-minute)*MINUTE
        marks = []
        for i,m in enumerate(universe.members):
            if minute <= 20:
                event = end-timedelta(seconds=1)
                value = fixed[i%8]*exp(.00023*draw("market",minute)+.00019*draw(m.sector,minute)
                                       +.00035*draw(m.symbol,minute))
                mark = Mark(event=event,received=event+timedelta(milliseconds=40+i),price=value)
            else:
                p = next((p for p in m.prints if p.sequence == 2*(minute-20) and p.received <= end),None)
                mark = Mark(event=p.event,received=p.received,price=p.price) if p else None
            marks.append(mark)
        yield Clock(end=end,values=tuple(marks))


def simulated_call(symbol, spot, end, expiry, rate, vol, age):
    years = (expiry-end).total_seconds()/YEAR
    forward = spot*exp(rate*years)
    premium = european(forward,forward,years,rate,vol,"CE",forward=True).price
    event = end-timedelta(milliseconds=age)
    return Quote(symbol=symbol,event=event,received=event+timedelta(milliseconds=40),expiry=expiry,
                 forward=forward,strike=forward,bid=premium*.99,ask=premium*1.01,size=50)


def generate(universe: Universe, rate: float, stress: Stress):
    if stress not in ("base","stale","high_index","late"):
        raise ValueError("Unsupported quote stress")
    if any(m.known>universe.cutoff-25*MINUTE or m.valid_from>universe.cutoff-25*MINUTE
           for m in universe.members):
        raise ValueError("Membership unavailable during lookback")
    caps = [m.start_price*m.float_shares for m in universe.members]
    total = fsum(caps)
    assets = tuple(Asset(symbol=m.symbol,sector=m.sector,weight=c/total)
                   for c,m in zip(caps,universe.members,strict=True))
    history = tuple(spot_history(universe))
    near, far = EXPIRIES["weekly"], EXPIRIES["monthly"]
    books = []
    for step, clock in enumerate(history[-6:]):
        end = clock.end
        if end == universe.cutoff:
            index = universe.index_end
        else:
            index = universe.index_start*fsum(a.weight*x.price/m.start_price for a,x,m in
                                               zip(assets,clock.values,universe.members,strict=True) if x)
            if None in clock.values:
                raise ValueError("Missing simulated index reference")
        quotes = []
        for j, expiry in enumerate((near,far)):
            vol = .154 + .008*j + .001*step
            if stress == "high_index" and step==5:
                vol = .49
            quotes.append(simulated_call("INDEX",index,end,expiry,rate,vol,200))
            for i,(asset,mark) in enumerate(zip(assets,clock.values,strict=True)):
                if mark is None:
                    continue
                vol = .205 + .005*(i%5) + .006*(i%13) + .001*(step%3) + .009*j
                age = 4100 if stress=="stale" and i==0 and step==5 else 210+5*i
                quotes.append(simulated_call(asset.symbol,mark.price,end,expiry,rate,vol,age))
        books.append(Book(end=end,rate=rate,spot=index,near=near,far=far,calls=tuple(quotes)))
    return Panel(effective=universe.cutoff-WINDOW,assets=assets,history=history,books=tuple(books))
