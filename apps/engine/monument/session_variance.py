"""Causal one-session volatility estimates on a fixed family of synthetic trials."""
from math import fsum, isfinite, log, sqrt
from typing import Literal

import numpy as np
from scipy.special import ndtri

from data.index_chain import Digest, Instant, Record
from data.variance_sessions import NAMES, WEIGHT, TOTAL, Session, close_time
from evidence.storage import digest
from monument.dependence import dispersion, pair_sum
from monument.implied_dependence import proxy
from qresearch.econometrics import fit_variance

Window = Literal["rolling","expanding"]
START=160
REFIT=20
HAR=("rv","week","month")
CONTROL=(*HAR,"implied")
EXTRA=("rho","spread","divergence")
FEATURES={
    "har":HAR,"har_iv":CONTROL,"regime":(*CONTROL,"dispersion","high"),
    **{name:(*CONTROL,feature) for name,feature in zip(("correlation","spread","divergence"),EXTRA)},
    "joint":(*CONTROL,*EXTRA),
    "bracket":(*HAR,"bracket_iv","bracket_rho","bracket_spread","bracket_divergence"),
}
ARMS=("last","historical","ewma","garch","har","iv","har_iv","regime","correlation","spread","divergence","joint","bracket")
FLOOR=1e-16


class Observation(Record):
    number: int
    end: Instant
    rv: float
    overnight: float
    squared: float
    dispersion: float
    week: float | None
    month: float | None
    high: bool | None
    missing: tuple[str,...]
    coverage: float
    implied: float
    rho: float | None
    spread: float | None
    divergence: float | None
    bracket_iv: float | None
    bracket_rho: float | None
    bracket_spread: float | None
    bracket_divergence: float | None


def implied_features(variance,corr):
    if variance is None:
        return (None,)*4
    if not np.isfinite(variance[0]) or variance[0]<=FLOOR:
        raise ValueError("Invalid index variance")
    if not np.isfinite(variance).all():
        return float(variance[0]),None,None,None
    index,*vols=np.sqrt(variance)
    _,_,den,value,flags=proxy(WEIGHT,np.asarray(vols),index)
    if flags:
        return float(variance[0]),None,None,None
    gap=None if corr is None else value-pair_sum(WEIGHT*vols,corr)/den
    return float(variance[0]),value,gap,float(WEIGHT@vols-index)


def observe(day: Session, history, returns):
    if day.number!=len(history)+1 or len(returns)!=day.number:
        raise ValueError("Unexpected observation order")
    moves=np.diff(np.log(day.index))
    rv=fsum(moves*moves)
    if rv<=FLOOR:
        raise ValueError("No measurable session variance")
    corr=None
    if len(returns)>=20:
        recent=np.asarray(returns[-20:])
        if np.min(recent.var(axis=0))>FLOOR:
            corr=np.corrcoef(recent.T)
    # C/S = 2 Φ(total sigma / 2) − 1. Missing quotes remain NaN internally.
    total=(2*ndtri((1+np.array([b.mid for b in day.calls],float))/2))**2
    exact=implied_features(total[1],corr)
    left,right=total[0],total[2]
    interior=None if np.any(right<left) else .5*(left+right)
    approx=implied_features(interior,corr)
    missing=tuple(NAMES[i] for i,x in enumerate(day.quote_received) if x is None)
    def average(n):
        return (fsum(x.rv for x in history[-(n-1):])+rv)/n if len(history)>=n-1 else None
    return Observation(number=day.number,end=day.end,rv=rv,overnight=float(moves[0]**2),
        squared=log(day.index[-1]/day.index[0])**2,dispersion=dispersion(WEIGHT,returns[-1]),
        week=average(5),month=average(22),
        high=bool(rv>np.median([o.rv for o in history[-60:]])) if len(history)>=60 else None,
        missing=missing,coverage=fsum(w for j,w in enumerate(WEIGHT) if day.quote_received[j+1]),
        implied=exact[0],rho=exact[1],spread=exact[2],divergence=exact[3],
        bracket_iv=approx[0],bracket_rho=approx[1],bracket_spread=approx[2],bracket_divergence=approx[3])


class Fit(Record):
    model: str
    samples: int
    columns: tuple[str,...]
    means: tuple[float,...] = ()
    scales: tuple[float,...] = ()
    coefficients: tuple[float,...] = ()
    residual_rmse: float | None = None
    condition: float | None = None
    reason: str | None = None


class Filter(Record):
    omega: float
    alpha: float
    beta: float
    next_variance: float
    target: float
    formation_qlike: float


class Formation(Record):
    first: int
    last: int
    through: Instant
    inputs: Digest
    garch: Filter | None
    garch_failure: str | None
    fits: tuple[Fit,...]


def regression(name, rows):
    columns=FEATURES[name]
    pairs=[]
    for i,(origin,target) in enumerate(zip(rows,rows[1:])):
        # Keep even the longest lookback inside the selected formation window.
        if i<21 or ("high" in columns and i<60):
            continue
        features=[getattr(origin,c) for c in columns]
        if None not in features:
            pairs.append((*features,target.rv))
    fields=dict(model=name,columns=columns,samples=len(pairs))
    if len(pairs)<60:
        return Fit(**fields,reason="insufficient_history")
    data=np.asarray(pairs,float)
    x,y=data[:,:-1],data[:,-1]
    mean,scale=x.mean(axis=0),x.std(axis=0)
    if np.min(scale)<1e-14:
        return Fit(**fields,reason="constant_feature")
    design=np.column_stack((np.ones(len(y)),(x-mean)/scale))
    try:
        coefs,_,rank,s=np.linalg.lstsq(design,y,rcond=None)
    except np.linalg.LinAlgError:
        return Fit(**fields,reason="solver_failure")
    if rank<len(columns)+1 or s[0]/s[-1]>1e8 or not np.isfinite(coefs).all():
        return Fit(**fields,reason="singular_design")
    return Fit(**fields,coefficients=tuple(coefs),means=tuple(mean),scales=tuple(scale),
               condition=float(s[0]/s[-1]),residual_rmse=float(np.sqrt(np.mean((y-design@coefs)**2))))


def form(rows,window):
    train=rows[-START:] if window=="rolling" else rows
    if len(train)<START or window not in ("rolling","expanding"):
        raise ValueError("Invalid formation")
    squared=np.asarray([o.squared for o in train])
    try:
        fit=Filter(**fit_variance(squared))
        if (fit.omega<=0 or min(fit.alpha,fit.beta)<0 or fit.alpha+fit.beta>=1
                or fit.next_variance<=FLOOR or fit.target<=FLOOR):
            raise ValueError("Nonstationary or invalid variance")
    except (ValueError,ArithmeticError,np.linalg.LinAlgError):
        fit=None
    ewma=fsum(squared[:5])/5
    for v in squared[5:]:
        ewma=.94*ewma+.06*v
    record=Formation(first=train[0].number,last=train[-1].number,through=train[-1].end,
        inputs=digest([o.model_dump(mode="json") for o in train]),garch=fit,
        garch_failure=None if fit else "garch_fit_failed",
        fits=tuple(regression(name,train) for name in FEATURES))
    return record,ewma,fit.next_variance if fit else None


class Estimate(Record):
    model: str
    variance: float | None
    sigma: float | None
    reason: str | None


class Issue(Record):
    protocol: Digest
    source: Digest
    inputs: Digest
    formation: Digest
    issued: Instant
    due: Instant
    observation: Observation
    estimates: tuple[Estimate,...]


def estimate(name,v,reason=None):
    if not reason and (v is None or not isfinite(v) or v<=FLOOR or v>1):
        reason="outside_variance_domain"
    if reason:
        return Estimate(model=name,variance=None,sigma=None,reason=reason)
    return Estimate(model=name,variance=v,sigma=sqrt(v),reason=None)


def predict(origin,formation,ewma,garch):
    if not formation.last<=origin.number<formation.last+REFIT or formation.through>origin.end:
        raise ValueError("Out of formation")
    values={name:estimate(name,v) for name,v in (
        ("last",origin.rv),("historical",origin.month),("ewma",ewma),("iv",origin.implied))}
    values["garch"]=estimate("garch",garch,formation.garch_failure)
    for fit in formation.fits:
        x=[getattr(origin,c) for c in fit.columns]
        if fit.reason or None in x:
            values[fit.model]=estimate(fit.model,None,fit.reason or "missing_feature")
            continue
        z=(np.array(x,float)-fit.means)/fit.scales
        values[fit.model]=estimate(fit.model,float(np.r_[1.,z]@fit.coefficients))
    return tuple(values[m] for m in ARMS)


def issue_days(days, window, source, protocol, persist):
    """Freeze each issue before requesting another session from the iterator."""
    rows,returns,formations,issued=[],[],[],[]
    previous=None
    prefix=digest(["variance-input-v1",window])
    for day in days:
        if previous is not None and previous.index[-1]!=day.index[0]:
            raise ValueError("Discontinuous index")
        start=previous.members if previous else np.full(50,100.)
        change=np.asarray(day.members)/start-1
        if abs(WEIGHT@change-(day.index[-1]/day.index[0]-1))>1e-11:
            raise ValueError("Basket does not reconcile")
        returns.append(change)
        obs=observe(day,rows,returns)
        rows.append(obs)
        prefix=digest([prefix,day.model_dump(mode="json")])
        previous=day
        if day.number<START or day.number==TOTAL:
            continue
        if (day.number-START)%REFIT==0:
            formation,ewma,garch=form(rows,window)
            formations.append(formation)
            fit_id=digest(formation.model_dump(mode="json"))
        else:
            ewma=.94*ewma+.06*obs.squared
            g=formation.garch
            if g is not None:
                garch=g.omega+g.alpha*obs.squared+g.beta*garch
        item=Issue(protocol=protocol,source=source,inputs=prefix,formation=fit_id,
                   issued=obs.end,due=close_time(obs.number+1),observation=obs,
                   estimates=predict(obs,formation,ewma,garch))
        persist(item)
        issued.append(item)
    return tuple(rows),tuple(formations),tuple(issued)
