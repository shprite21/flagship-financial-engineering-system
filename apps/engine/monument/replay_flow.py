"""Closed-window volume, OI and premium comparisons on synthetic observations."""
from math import fsum, sqrt
from typing import Literal

from data.activity_path import Activity, DATES, STEP, Stream
from data.index_chain import Record
from monument.intraday import MINUTE, YEAR
from qresearch.index_options import european


class Window(Record):
    lots: int | None
    expected: float | None
    relative: float | None
    z: float | None
    percentile: float | None
    reason: Literal["warmup","missing_counter","counter_reset","zero_expected","short_history","no_variation"] | None


class ActivityState(Record):
    stream: Stream
    one: Window
    five: Window
    acceleration: int | None
    vwap: float | None
    oi: int | None
    oi_change: int | None
    joint: str | None


class Premium(Record):
    side: Literal["CE","PE"]
    last: float | None
    change: float | None
    simple: float | None
    acceleration: float | None
    delta: float | None
    absolute_delta: float | None
    gamma: float | None
    prior_delta: float | None
    residual: float | None
    equivalent: float | None
    reason: Literal["warmup","price_gap","prior_gap","small_delta"] | None


def increments(series: Activity, start, n):
    if (len(series.points)!=4*n or series.expiry<=start+n*MINUTE or len(series.prior)>len(DATES)
            or any(h.start!=DATES[j] or not h.start+n*MINUTE<=h.available<=start or len(h.lots)!=n
                   for j,h in enumerate(series.prior))):
        raise ValueError("Conflicting counter contract or prior clock")
    last = 0
    for i,point in enumerate(series.points):
        if point is None:
            last = None
            yield None,"missing_counter"
            continue
        if point.event!=start+STEP*i or not point.event<=point.received<=start+(i//4+1)*MINUTE:
            raise ValueError("Counter is unavailable at cutoff")
        current = point.counter
        if last is None:
            yield None,"missing_counter"
        elif current<last:
            yield None,"counter_reset"
        else:
            yield current-last,None
        last = current


def volume(deltas, prior, end, width):
    empty = dict(lots=None,expected=None,relative=None,z=None,percentile=None)
    if end<width:
        return Window(**empty,reason="warmup")
    group = deltas[(end-width)*4:end*4]
    reason = next((err for _,err in group if err),None)
    if reason:
        return Window(**empty,reason=reason)
    now = sum(x for x,_ in group)
    expected = [sum(day.lots[end-width:end]) for day in prior]
    if len(expected)!=10:
        return Window(**(empty | dict(lots=now)),reason="short_history")
    avg = fsum(expected)/len(expected)
    std = sqrt(fsum((v-avg)**2 for v in expected)/len(expected))
    rank = sum(v<=now for v in expected)/len(expected)
    return Window(lots=now,expected=avg,relative=now/avg if avg else None,percentile=rank,
                  z=(now-avg)/std if std else None,reason="zero_expected" if not avg else "no_variation" if not std else None)


def direction(value):
    return "up" if value>0 else "down" if value<0 else "flat"


def states(series, bars):
    stream = series.stream
    deltas = list(increments(series,bars[0].start,len(bars)))
    old = None
    accumulated, total = 0.,0
    continuous = True
    for n,row in enumerate(bars,1):
        one = volume(deltas,series.prior,n,1)
        five = volume(deltas,series.prior,n,5)
        chunk = series.points[(n-1)*4:n*4]
        last = chunk[-1]
        if one.lots is None:
            continuous = False
        if continuous:
            accumulated += fsum(x*point.price for (x,_),point in zip(deltas[(n-1)*4:n*4],chunk,strict=True))
            total += one.lots
        before = series.points[(n-1)*4-1] if n>1 else None
        prior_oi = series.initial_oi if n==1 else before.oi if before else None
        oi_change = last.oi-prior_oi if last and prior_oi is not None else None
        current, previous = getattr(row,stream), getattr(bars[n-2],stream) if n>1 else None
        joint = None
        if current and previous and oi_change is not None:
            joint = direction(current.last-previous.last)+" / "+direction(oi_change)
        yield ActivityState(stream=stream,one=one,five=five,
              acceleration=one.lots-old if old is not None and one.lots is not None else None,
              vwap=accumulated/total if continuous and total else None,
              oi=last.oi if last else None,oi_change=oi_change,joint=joint)
        old = one.lots


def premiums(side, bars, model):
    previous = old_delta = old_change = None
    for i,row in enumerate(bars):
        candle = getattr(row,side)
        last = candle.last if candle else None
        change = last-previous if last is not None and previous is not None else None
        exposure = None
        if candle:
            years = (model.expiry-candle.last_event).total_seconds()/YEAR
            exposure = european(row.spot.last,model.strike,years,model.rate,model.option_vol,side,dividend=model.dividend)
        ready = change is not None and old_delta is not None
        reason = ("price_gap" if not candle else "warmup" if i==0 else "prior_gap" if not ready else
                  "small_delta" if abs(old_delta)<.01 else None)
        yield Premium(side=side,last=last,change=change,simple=change/previous if ready else None,
            acceleration=change-old_change if ready and old_change is not None else None,
            delta=exposure.delta if exposure else None,absolute_delta=abs(exposure.delta) if exposure else None,
            gamma=exposure.gamma if exposure else None,prior_delta=old_delta,
            residual=change-old_delta*(row.spot.last-bars[i-1].spot.last) if ready else None,
            equivalent=change/old_delta if reason is None else None,reason=reason)
        previous,old_delta,old_change = last,exposure.delta if exposure else None,change
