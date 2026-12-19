"""Matched Brier diagnostics and counterfactual next-open index option comparisons."""
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from math import fsum, sqrt
from typing import Literal

import numpy as np

from data.direction_panel import Panel
from data.index_chain import Digest, Instant, Record
from monument.direction_model import ARMS, Issue, Triple, label
from monument.variance_scores import Comparison, blocks, mean
from qresearch.index_options import european
from qresearch.research_validation import by_adjust, hac_mean

REFERENCE = ARMS.index("M0")
FAMILY = (len(ARMS)-1)*8
LOT, CAPITAL = 50, 10_000_000  # units and paise per independent comparison
Side = Literal["CE", "PE"]
Totals = tuple[int, int, int]


class PriceCase(Record):
    side: Side
    fair: float
    ask_paise: Totals
    intrinsic_paise: int
    gross_paise: int
    net_paise: Totals
    reason: Literal["depth", "budget"] | None


class Loss(Record):
    model: str
    brier: float | None
    side: Side | None


class Match(Record):
    id: Digest
    issue: Issue
    split: Literal["validation", "reserved"]
    opening_time: Instant
    opening: float
    close: float
    depth: int
    actual: int
    common: bool
    options: tuple[PriceCase, PriceCase]
    losses: tuple[Loss, ...]


def paise(value):
    return int((value*100).to_integral_value(rounding=ROUND_HALF_UP))


def mark(side, strike, opening, close, total_sigma, depth):
    """Independent one-lot comparison. Use identical affordable dates across all cost levels."""
    remaining = 375/(365*1440)
    fair = european(opening, strike, remaining, 0., total_sigma*sqrt(.8/remaining), side).price
    asks = tuple(5*int((Decimal(str(fair))*(100+k)/5).to_integral_value(rounding=ROUND_CEILING))
                 for k in (1,2,3))
    spread = Decimal(str(close))-Decimal(str(strike))
    payout = paise(max(Decimal(0),spread if side=="CE" else -spread)*LOT)
    reason = "depth" if depth<LOT else "budget" if LOT*asks[-1]+6000>CAPITAL else None
    gross = payout-paise(Decimal(str(fair))*LOT)
    net = tuple(payout-LOT*ask-k*2000 for k,ask in enumerate(asks,1))
    return PriceCase(side=side, fair=fair, ask_paise=asks, intrinsic_paise=payout, reason=reason,
                     gross_paise=gross if not reason else 0, net_paise=net if not reason else (0,0,0))


def side_for(p):
    if p is None:
        return None
    down, _, up = p
    if up>=.50 and up-down>=.10:
        return "CE"
    if down>=.50 and down-up>=.10:
        return "PE"
    return None


def match(key: str, issue: Issue, target: Panel):
    r = issue.origin
    opening_time = target.end-timedelta(minutes=375)
    if (r.number+1!=target.number or r.close!=target.previous or issue.due!=target.end
            or not r.end<opening_time<issue.due or tuple(e.model for e in issue.estimates)!=ARMS):
        raise ValueError("Direction target mismatch")
    depth = 25 if target.number%17==0 else 100
    prices = tuple(mark(side, r.close, target.opening, target.close, r.fields["iv"], depth) for side in ("CE","PE"))
    actual = label(r.close, target.close)
    losses = []
    for e in issue.estimates:
        p = e.probabilities
        if (p is None)!=(e.reason is not None) or (p and (min(p)<0 or max(p)>1 or abs(fsum(p)-1)>1e-12)):
            raise ValueError("Invalid class probabilities")
        brier = None if p is None else fsum((x-(j==actual))**2 for j,x in enumerate(p))
        losses.append(Loss(model=e.model,brier=brier,side=side_for(p)))
    return Match(id=key,issue=issue,split="reserved" if target.number>240 else "validation",
                 opening_time=opening_time,opening=target.opening,close=target.close,actual=actual,
                 depth=depth,common=all(x.brier is not None for x in losses),options=prices,losses=tuple(losses))


class Bin(Record):
    count: int
    predicted: float | None
    observed: float | None


class Score(Record):
    model: str
    eligible: int
    available: float | None
    brier: float | None
    paired: Comparison
    wide: float | None
    narrow: float | None
    first: float | None
    second: float | None
    forecast: Triple | None
    calibration: tuple[Bin, Bin, Bin]
    abstained: int
    excluded: int
    cases: int
    gross_paise: int | None
    net_paise: Totals | None


class Summary(Record):
    split: str
    common: int
    wide: int
    observed: Triple | None
    scores: tuple[Score, ...]


def contrast(rows, j):
    pairs = [m for m in rows if m.losses[j].brier is not None and m.losses[REFERENCE].brier is not None]
    delta = [m.losses[j].brier-m.losses[REFERENCE].brier for m in pairs]
    args = dict(count=len(delta),delta=mean(delta))
    if j==REFERENCE:
        return Comparison(**args,reason="benchmark")
    if len(delta)<60:
        return Comparison(**args,reason="short_sample")
    if any(a.issue.due!=b.issue.origin.end for a,b in zip(pairs,pairs[1:])):
        return Comparison(**args,reason="nonconsecutive")
    x = np.asarray(delta)
    h = hac_mean(x,lag=5)
    if h["standard_error"]<=1e-14 or np.std(x)<1e-12:
        return Comparison(**args,reason="no_variation")
    half = h["standard_error"]*1.959963984540054
    p = h["two_sided_p"]
    return Comparison(**args,hac=(args["delta"]-half,args["delta"]+half),p_value=p,
                      adjusted=by_adjust([p]+[1.]*(FAMILY-1))[0],block5=blocks(x,5),block10=blocks(x,10))


def summarize(matches, split):
    rows = [r for r in matches if r.split==split]
    common = [r for r in rows if r.common]
    midpoint = rows[40].issue.due
    scores = []
    for j, name in enumerate(ARMS):
        available = [r.losses[j].brier for r in rows if r.losses[j].brier is not None]
        probs = [r.issue.estimates[j].probabilities for r in common]
        bins = []
        for index in range(3):
            group = [(p[2],r.actual==2) for p,r in zip(probs,common,strict=True) if min(2,int(p[2]*3))==index]
            bins.append(Bin(count=len(group),predicted=mean([v for v,_ in group]),observed=mean([y for _,y in group])))
        options = [r.options[0 if r.losses[j].side=="CE" else 1] for r in common if r.losses[j].side]
        cases = [c for c in options if not c.reason]
        scores.append(Score(model=name,eligible=len(available),available=mean(available),
            brier=mean([r.losses[j].brier for r in common]),paired=contrast(rows,j),
            wide=mean([r.losses[j].brier for r in common if r.issue.origin.wide]),
            narrow=mean([r.losses[j].brier for r in common if not r.issue.origin.wide]),
            first=mean([r.losses[j].brier for r in common if r.issue.due<midpoint]),
            second=mean([r.losses[j].brier for r in common if r.issue.due>=midpoint]),
            forecast=tuple(np.mean(probs,axis=0)) if probs else None,calibration=tuple(bins),
            abstained=len(common)-len(options),excluded=len(options)-len(cases),cases=len(cases),
            gross_paise=sum(c.gross_paise for c in cases) if common else None,
            net_paise=tuple(sum(c.net_paise[k] for c in cases) for k in range(3)) if common else None))
    observed = tuple(mean([r.actual==k for r in common]) for k in range(3)) if common else None
    return Summary(split=split,common=len(common),observed=observed,
                   wide=sum(r.issue.origin.wide for r in common),scores=tuple(scores))
