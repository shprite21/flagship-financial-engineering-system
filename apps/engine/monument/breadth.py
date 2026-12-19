"""Constituent attribution with beginning weights and no missing-weight redistribution."""
from datetime import timedelta
from math import fsum, sqrt
from typing import Literal

from data.index_chain import Digest, Identifier, Instant, Record
from data.index_members import Member, Universe, WINDOW
from evidence.storage import digest


class Row(Record):
    symbol: Identifier
    sector: Identifier
    source: Digest
    weight: float
    start: float
    last: float | None = None
    change: float | None = None
    contribution: float | None = None
    cash: float
    volume: int | None = None
    relative_volume: float | None = None
    vwap: float | None = None
    mean_close: float | None = None
    above_vwap: bool | None = None
    above_mean: bool | None = None
    high: bool | None = None
    low: bool | None = None
    reason: Literal["missing_prior", "missing_trade"] | None = None


class Group(Record):
    name: Identifier
    expected: int
    observed: int
    weight: float
    covered: float
    advances: int
    declines: int
    unchanged: int
    contribution: float
    ratio: float | None = None
    net_fraction: float | None = None
    weighted_net: float | None = None
    equal_return: float | None = None
    weighted_return: float | None = None
    dispersion: float | None = None
    weighted_dispersion: float | None = None
    above_vwap: float | None = None
    above_mean: float | None = None
    highs: int | None = None
    lows: int | None = None
    relative_volume: float | None = None


class Point(Record):
    end: Instant
    advances: int
    declines: int
    unchanged: int
    covered: float
    contribution: float


class Result(Record):
    start: Instant
    end: Instant
    index_return: float
    members: tuple[Row, ...]
    sectors: tuple[Group, ...]
    total: Group
    history: tuple[Point, ...]
    unobserved_weight: float
    residual: float
    cash_yield: float
    weight_hhi: float
    top_eight_weight: float
    top_eight_gross_share: float | None
    participation: Literal["confirms", "contradicts", "mixed", "incomplete"]


def attribute(member: Member, weight: float):
    start = member.start_price
    info = dict(symbol=member.symbol, sector=member.sector, source=digest(member.model_dump(mode="json")),
                weight=weight, start=start, cash=weight*member.cash_per_share/start)
    trades = member.prints
    if sum(t.sequence <= 10 for t in trades) < 10:
        return Row(**info, reason="missing_prior")
    if len(trades) < 20:
        return Row(**info, reason="missing_trade")
    prior, current = trades[:10], trades[10:]
    volume = sum(t.quantity for t in current)
    vwap = fsum(t.quantity*t.price for t in current)/volume
    mean = fsum(t.price for t in current[1::2])/5
    last = current[-1].price
    change = last/start-1
    return Row(**info, last=last, change=change, contribution=weight*change, volume=volume,
               relative_volume=volume/sum(t.quantity for t in prior), vwap=vwap, mean_close=mean,
               above_vwap=last>vwap, above_mean=last>mean, high=last>max(t.price for t in prior),
               low=last<min(t.price for t in prior))


def summarize(name, rows):
    seen = [r for r in rows if r.reason is None]
    n = len(seen)
    weight = fsum(r.weight for r in rows)
    contribution = fsum(r.contribution for r in seen)
    up, down = sum(r.change>0 for r in seen), sum(r.change<0 for r in seen)
    fields = dict(name=name, expected=len(rows), observed=n, advances=up, declines=down, unchanged=n-up-down,
                  weight=weight, covered=fsum(r.weight for r in seen), contribution=contribution)
    if n != len(rows):
        return Group(**fields)
    avg = fsum(r.change for r in seen)/n
    weighted = contribution/weight
    return Group(**fields, ratio=up/down if down else None,
                 net_fraction=(up-down)/n,
                 weighted_net=fsum(r.weight*((r.change>0)-(r.change<0)) for r in seen)/weight,
                 equal_return=avg, weighted_return=weighted,
                 dispersion=sqrt(fsum((r.change-avg)**2 for r in seen)/n),
                 weighted_dispersion=sqrt(fsum(r.weight*(r.change-weighted)**2 for r in seen)/weight),
                 above_vwap=sum(r.above_vwap for r in seen)/n, above_mean=sum(r.above_mean for r in seen)/n,
                 highs=sum(r.high for r in seen), lows=sum(r.low for r in seen),
                 relative_volume=fsum(r.relative_volume for r in seen)/n)


def point(universe, weights, minute):
    end = universe.cutoff-WINDOW+timedelta(minutes=minute)
    seen = []
    for member, w in zip(universe.members, weights, strict=True):
        # No late revision of the earlier close. Require every trade through this minute.
        visible = [p for p in member.prints if p.sequence <= 10+2*minute and p.received <= end]
        if len(visible) == 10+2*minute:
            seen.append((w, visible[-1].price/member.start_price-1))
    return Point(end=end, advances=sum(r>0 for _,r in seen), declines=sum(r<0 for _,r in seen),
                 unchanged=sum(r==0 for _,r in seen), covered=fsum(w for w,_ in seen),
                 contribution=fsum(w*r for w,r in seen))


def analyze(universe: Universe):
    # Membership and floats are known by the opening mark. The denominator includes absent members.
    caps = [m.start_price*m.float_shares for m in universe.members]
    total_cap = fsum(caps)
    weights = [cap/total_cap for cap in caps]
    rows = tuple(attribute(m,w) for m,w in zip(universe.members, weights, strict=True))
    total = summarize("ALL", rows)
    groups = tuple(summarize(s,[r for r in rows if r.sector==s]) for s in sorted({r.sector for r in rows}))
    index = universe.index_end/universe.index_start-1
    largest = sorted(rows, key=lambda r:(-r.weight,r.symbol))[:8]
    share = None
    participation = "incomplete"
    if total.observed == total.expected:
        gross = fsum(abs(r.contribution) for r in rows)
        if gross:
            share = fsum(abs(r.contribution) for r in largest)/gross
        align = index*total.net_fraction
        participation = "confirms" if align>0 else "contradicts" if align<0 else "mixed"
    return Result(start=universe.cutoff-WINDOW, end=universe.cutoff, index_return=index,
                  members=rows, sectors=groups, total=total, history=tuple(point(universe,weights,i) for i in range(1,6)),
                  unobserved_weight=fsum(r.weight for r in rows if r.reason is not None),
                  residual=index-total.contribution, cash_yield=fsum(r.cash for r in rows),
                  weight_hhi=fsum(w*w for w in weights), top_eight_weight=fsum(r.weight for r in largest),
                  top_eight_gross_share=share, participation=participation)
