"""Descriptive price statistics on one uninterrupted synthetic minute grid."""
from math import fsum, log, sqrt, tanh
from typing import Literal

from data.activity_path import Reference
from data.index_chain import Instant, Record
from monument.forecast import FLOOR
from monument.intraday import Candle

HORIZONS = (1,5,15,30)


class Move(Record):
    minutes: int
    origin: Instant | None = None
    simple: float | None = None
    change: float | None = None
    slope: float | None = None
    r2: float | None = None
    scale: float | None = None
    score: float | None = None
    reason: Literal["warmup","zero_variance","outside_domain"] | None = None


class Strength(Record):
    tr: float
    atr14: float | None
    ema20_gap: float | None
    twap_gap: float
    rsi14: float | None
    parkinson: float | None
    width_ratio: float | None
    breakout: Literal["above","below","inside"] | None
    lag1: float | None
    skew: float | None
    excess: float | None
    persistence: float | None
    reversals: int | None
    intraday: float
    opening_gap: float
    day_high: float
    day_low: float
    opening_high: float | None
    opening_low: float | None
    moves: tuple[Move,...]


class Levels(Record):
    pivot: float
    resistance: tuple[float,float,float]
    support: tuple[float,float,float]


def pivots(ref):
    if not ref.low<=ref.close<=ref.high:
        raise ValueError("Invalid reference OHLC")
    h,l = ref.high,ref.low
    p = (h+l+ref.close)/3
    return Levels(pivot=p,resistance=(2*p-l,p+h-l,h+2*(p-l)),support=(2*p-h,p-h+l,l-2*(h-p)))


def move(prices, returns, horizon):
    if len(prices)<=horizon:
        return Move(minutes=horizon,reason="warmup")
    first = prices[-horizon-1]
    levels = [log(p.last/first.last) for p in prices[-horizon-1:]]
    n = horizon+1
    avg = fsum(levels)/n
    xx = n*(n*n-1)/12
    yy = fsum((x-avg)**2 for x in levels)
    cross = fsum((i-horizon/2)*v for i,v in enumerate(levels))
    fields = dict(minutes=horizon,origin=first.last_event,simple=prices[-1].last/first.last-1,change=levels[-1],
                  slope=cross/xx,r2=min(1.,cross**2/(xx*yy)) if yy>FLOOR else None)
    if len(returns)<horizon+20:
        return Move(**fields,reason="warmup")
    block = returns[-horizon-20:]
    if max(map(abs,block))>.05:
        return Move(**fields,reason="outside_domain")
    variance = fsum(r*r for r in block[:20])/20
    if variance<=FLOOR:
        return Move(**fields,reason="zero_variance")
    scale = sqrt(horizon*variance)
    return Move(**fields,scale=scale,score=tanh(levels[-1]/scale))


def rsi(changes):
    if len(changes)<14:
        return None
    pos = fsum(max(0.,x) for x in changes[:14])/14
    neg = fsum(max(0.,-x) for x in changes[:14])/14
    for x in changes[14:]:
        pos = (13*pos+max(x,0.))/14
        neg = (13*neg+max(-x,0.))/14
    return 50. if pos+neg==0 else 100*pos/(pos+neg)


def moments(values):
    if len(values)<20:
        return dict(lag1=None,skew=None,excess=None,persistence=None,reversals=None)
    x = values[-20:]
    avg = fsum(x)/20
    centered = [v-avg for v in x]
    variance = fsum(v*v for v in centered)/20
    a,b = fsum(x[:-1])/19,fsum(x[1:])/19
    left = [v-a for v in x[:-1]]
    right = [v-b for v in x[1:]]
    den = sqrt(fsum(v*v for v in left)*fsum(v*v for v in right))
    signs = [v*w for v,w in zip(x,x[1:]) if v*w!=0]
    return dict(lag1=fsum(v*w for v,w in zip(left,right))/den if den>FLOOR else None,
                skew=fsum(v**3 for v in centered)/20/variance**1.5 if variance>FLOOR else None,
                excess=fsum(v**4 for v in centered)/20/variance**2-3 if variance>FLOOR else None,
                persistence=sum(v>0 for v in signs)/len(signs) if signs else None,
                reversals=sum(v<0 for v in signs) if signs else None)


def strength(prices: list[Candle], prior: Reference):
    if not prices or not prior.low<=prior.close<=prior.high or prior.as_of>=prices[0].last_event:
        raise ValueError("Invalid session reference")
    last = prices[-1]
    if last.twap is None or any(not p.low<=min(p.first,p.last)<=max(p.first,p.last)<=p.high for p in prices):
        raise ValueError("Missing underlying or invalid bar")
    changes = [b.last-a.last for a,b in zip(prices,prices[1:])]
    returns = [log(b.last/a.last) for a,b in zip(prices,prices[1:])]
    tr = [max(p.high-p.low,abs(p.high-base),abs(p.low-base))
          for p,base in zip(prices,[prior.close]+[c.last for c in prices[:-1]],strict=True)]
    width = [log(p.high/p.low)**2 for p in prices[-20:]]
    breakout = None
    if len(prices)>=21:
        window = prices[-21:-1]
        breakout = ("above" if last.last>max(p.high for p in window) else
                    "below" if last.last<min(p.low for p in window) else "inside")
    return Strength(tr=tr[-1],atr14=fsum(tr[-14:])/14 if len(tr)>=14 else None,
        ema20_gap=last.last/last.ema20-1 if last.ema20 else None,twap_gap=last.last/last.twap-1,
        rsi14=rsi(changes),parkinson=fsum(width)/(80*log(2)) if len(width)==20 else None,
        width_ratio=fsum(width[10:])/fsum(width[:10]) if len(width)==20 and fsum(width[:10])>FLOOR else None,
        breakout=breakout,opening_gap=prices[0].first/prior.close-1,intraday=last.last/prices[0].first-1,
        day_high=max(p.high for p in prices),day_low=min(p.low for p in prices),
        opening_high=max(p.high for p in prices[:15]) if len(prices)>=15 else None,
        opening_low=min(p.low for p in prices[:15]) if len(prices)>=15 else None,
        moves=tuple(move(prices,returns,h) for h in HORIZONS),**moments(returns))
