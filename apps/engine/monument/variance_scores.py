"""Matched next-session losses and uncertainty. Never bridge a gap for inference."""
from math import fsum,log
from typing import Literal

import numpy as np

from data.index_chain import Digest, Record
from monument.session_variance import ARMS, Issue, Observation
from qresearch.research_validation import by_adjust, hac_mean

Split=Literal["validation","reserved"]
FAMILY=(len(ARMS)-1)*2*2*2
INTERVAL=tuple[float,float]


class Loss(Record):
    model: str
    qlike: float | None
    error: float | None


class Match(Record):
    id: Digest
    issue: Issue
    split: Split
    realized: float
    overnight: float
    common: bool
    losses: tuple[Loss,...]


class Comparison(Record):
    count: int
    delta: float | None
    reason: str | None = None
    hac: INTERVAL | None = None
    p_value: float | None = None
    adjusted: float | None = None
    block5: INTERVAL | None = None
    block10: INTERVAL | None = None


class Score(Record):
    model: str
    reference: str
    eligible: int
    available_qlike: float | None
    common: int
    qlike: float | None
    bias: float | None
    mae: float | None
    high: float | None
    low: float | None
    paired: Comparison


class Summary(Record):
    split: Split
    matched: int
    common: int
    high: int
    scores: tuple[Score,...]


def mean(values):
    return fsum(values)/len(values) if values else None


def match(key: str,issue: Issue,target: Observation):
    if (issue.issued!=issue.observation.end or issue.due!=target.end or issue.issued>=issue.due or
            target.number!=issue.observation.number+1 or tuple(e.model for e in issue.estimates)!=ARMS):
        raise ValueError("Maturity, model or information clock mismatch")
    losses=[]
    for e in issue.estimates:
        if e.variance is None:
            losses.append(Loss(model=e.model,qlike=None,error=None))
        else:
            losses.append(Loss(model=e.model,qlike=log(e.variance)+target.rv/e.variance,
                               error=e.variance-target.rv))
    return Match(id=key,issue=issue,split="reserved" if target.number>240 else "validation",
                 realized=target.rv,overnight=target.overnight,common=all(l.error is not None for l in losses),
                 losses=tuple(losses))


def blocks(values,length):
    rng=np.random.default_rng(41973)
    n=len(values)
    offsets=rng.integers(n,size=(1000,(n+length-1)//length))
    indices=(offsets[:,:,None]+np.arange(length))%n
    means=values[indices.reshape(1000,-1)[:,:n]].mean(axis=1)
    return tuple(np.quantile(means,[.025,.975]))


def compare(rows,j,k):
    dates=[]
    values=[]
    for row in rows:
        a,b=row.losses[j].qlike,row.losses[k].qlike
        if a is not None and b is not None:
            dates.append(row.issue.observation.number)
            values.append(a-b)
    n=len(values)
    args=dict(count=n,delta=mean(values))
    if j==k:
        return Comparison(**args,reason="benchmark")
    if n<60:
        return Comparison(**args,reason="short_sample")
    if any(b!=a+1 for a,b in zip(dates,dates[1:])):
        return Comparison(**args,reason="nonconsecutive")
    x=np.asarray(values)
    result=hac_mean(x,lag=5)
    se=result["standard_error"]
    if se<=1e-14 or np.std(x)<1e-12:
        return Comparison(**args,reason="no_variation")
    half=1.959963984540054*se
    # Pad the unobserved members of the predeclared family with p=1. This is an
    # upper bound on the adjusted value, without inspecting another selection.
    p=result["two_sided_p"]
    adjusted=by_adjust([p]+[1.]*(FAMILY-1))[0]
    return Comparison(**args,hac=(args["delta"]-half,args["delta"]+half),p_value=p,adjusted=adjusted,
                      block5=blocks(x,5),block10=blocks(x,10))


def summarize(rows,split: Split):
    selected=[r for r in rows if r.split==split]
    common=[r for r in selected if r.common]
    high=[r for r in common if r.issue.observation.high]
    low=[r for r in common if not r.issue.observation.high]
    scores=[]
    for j,name in enumerate(ARMS):
        ref="har_iv" if name in ("correlation","spread","divergence","joint","bracket") else "ewma"
        available=[r.losses[j].qlike for r in selected if r.losses[j].qlike is not None]
        errors=[r.losses[j].error for r in common]
        scores.append(Score(model=name,reference=ref,eligible=len(available),available_qlike=mean(available),
                     common=len(common),qlike=mean([r.losses[j].qlike for r in common]),bias=mean(errors),
                     mae=mean([abs(x) for x in errors]),high=mean([r.losses[j].qlike for r in high]),
                     low=mean([r.losses[j].qlike for r in low]),paired=compare(selected,j,ARMS.index(ref))))
    return Summary(split=split,matched=len(selected),common=len(common),high=len(high),scores=tuple(scores))
