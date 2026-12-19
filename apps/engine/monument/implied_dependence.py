"""Two-expiry forward-ATM call proxy, using total variance between observed expiries."""
from datetime import timedelta
from math import exp, fsum, isclose, sqrt
from statistics import NormalDist

import numpy as np

from data.correlation_panel import YEAR, Book, Clock, Quote
from data.index_chain import Identifier, Instant, Record
from monument.dependence import dispersion, pair_sum

NORMAL = NormalDist()
TRIPLE = tuple[float,float,float]


class Exclusion(Record):
    name: Identifier
    reason: str


class Sector(Record):
    name: Identifier
    weight: float
    average_iv: float
    dispersion: float


class Term(Record):
    expiry: Instant
    interpolated: bool
    coverage: float
    observed: int
    excluded: tuple[Exclusion,...]
    age_min_ms: float | None
    age_max_ms: float | None
    index_iv: TRIPLE | None
    stock_ivs: tuple[TRIPLE | None,...]
    flags: tuple[str,...] = ()
    weighted_iv: float | None = None
    diagonal: float | None = None
    cross: float | None = None
    denominator: float | None = None
    raw: float | None = None
    implied: float | None = None
    matched_realized: float | None = None
    spread: float | None = None
    bid_scenario: float | None = None
    ask_scenario: float | None = None
    equal_weight: float | None = None
    bid_flags: tuple[str,...] = ()
    ask_flags: tuple[str,...] = ()
    equal_flags: tuple[str,...] = ()
    sectors: tuple[Sector,...] = ()


def invert_atm(q: Quote | None, end, spot, rate):
    if spot is None or q is None:
        return None,"missing"
    years = (q.expiry-end).total_seconds()/YEAR
    if years<=0 or q.received<q.event or q.received>end:
        return None,"clock"
    if (end-q.event).total_seconds()>3:
        return None,"stale"
    if q.bid<=0 or q.ask<q.bid or q.size<1 or q.ask-q.bid>.1*((q.ask+q.bid)/2):
        return None,"liquidity"
    if q.strike!=q.forward or not isclose(q.forward,spot*exp(rate*years),rel_tol=1e-12):
        return None,"forward"
    # At K=F, discounted forward value is spot for zero dividend yield.
    # C/S = 2 Phi(sigma sqrt(T)/2) - 1, with prices in (0,S).
    if .5*(1+q.ask/spot)>=1 or .5*(1+q.bid/spot)<=.5:
        return None,"bounds"
    marks = tuple(2*NORMAL.inv_cdf(.5*(1+price/spot))/sqrt(years)
                  for price in (q.bid,(q.ask+q.bid)/2,q.ask))
    return marks,None


def interpolate(left, right, ta, tb, target):
    if not 0<ta<target<tb:
        raise ValueError("No maturity extrapolation")
    frac = (target-ta)/(tb-ta)
    if any(y*y*tb<x*x*ta for x,y in zip(left,right,strict=True)):
        raise ValueError("Decreasing total variance")
    return tuple(sqrt(((1-frac)*ta*x*x+frac*tb*y*y)/target) for x,y in zip(left,right,strict=True))


def proxy(weights, vols, index):
    if (len(weights)<2 or weights.shape!=vols.shape or weights.ndim!=1 or
            not np.isfinite(weights).all() or not np.isfinite(vols).all() or
            np.any(weights<=0) or abs(fsum(weights)-1)>1e-12 or np.any(vols<0) or
            not np.isfinite(index) or index<0):
        raise ValueError("Invalid implied exposures")
    exposure = weights*vols
    diagonal = fsum(exposure**2)
    cross = index*index-diagonal
    den = pair_sum(exposure)
    if den<=1e-14:
        return diagonal,cross,den,None,("small_denominator",)
    value = cross/den
    maximum = fsum(exposure)
    minimum = max(0.,2*max(exposure)-maximum)
    flags = []
    if index>maximum+1e-12 or index<minimum-1e-12:
        flags.append("impossible_variance")
    if not -1-1e-12<=value<=1+1e-12:
        flags.append("outside_range")
    if value < -1/(len(weights)-1)-1e-12 or value>1+1e-12:
        flags.append("non_psd_uniform")
    return diagonal,cross,den,value,tuple(flags)


def analyze(assets, clock: Clock, book: Book, matrix):
    obs = {(q.symbol,q.expiry):q for q in book.calls}
    names = ["INDEX",*(a.symbol for a in assets)]
    end = book.end
    targets = (book.near,end+timedelta(days=12),book.far)
    if (clock.end!=end or not end<targets[0]<targets[1]<targets[2] or len(obs)!=len(book.calls)
            or any(name not in names or expiry not in (book.near,book.far) for name,expiry in obs)):
        raise ValueError("Unmatched books or timestamps")
    prices = [book.spot,*(m.price if m else None for m in clock.values)]
    w = np.array([a.weight for a in assets])
    fits = {(name,expiry):invert_atm(obs.get((name,expiry)),end,spot,book.rate)
            for name,spot in zip(names,prices,strict=True) for expiry in (book.near,book.far)}
    times = [(t-end).total_seconds()/YEAR for t in targets]
    terms = []
    for target in targets:
        interior = target==targets[1]
        ivs, excluded, ages = [],[],[]
        for name in names:
            if interior:
                left,reason = fits[name,book.near]
                right,second = fits[name,book.far]
                reason = reason or second
                mark = None
                if not reason:
                    try:
                        mark = interpolate(left,right,times[0],times[2],times[1])
                    except ValueError:
                        reason = "calendar"
            else:
                mark,reason = fits[name,target]
            if reason:
                excluded.append(Exclusion(name=name,reason=reason))
            ivs.append(mark)
            for expiry in ((book.near,book.far) if interior else (target,)):
                q = obs.get((name,expiry))
                if q:
                    ages.append((end-q.event).total_seconds()*1000)
        index, stocks = ivs[0], tuple(ivs[1:])
        fields = dict(expiry=target,interpolated=interior,excluded=tuple(excluded),index_iv=index,stock_ivs=stocks,
                      coverage=fsum(a.weight for a,v in zip(assets,stocks) if v),
                      observed=sum(v is not None for v in stocks),
                      age_min_ms=min(ages,default=None),age_max_ms=max(ages,default=None))
        if excluded:
            terms.append(Term(**fields,flags=("incomplete",)))
            continue
        bids,mid,asks = np.array(stocks).T
        diagonal,cross,den,value,flags = proxy(w,mid,index[1])
        sectors = []
        for name in sorted({a.sector for a in assets}):
            group = np.array([a.sector==name for a in assets])
            total = fsum(w[group])
            local = w[group]/total
            sectors.append(Sector(name=name,weight=total,average_iv=fsum(local*mid[group]),
                                  dispersion=dispersion(local,mid[group])))
        matched = None if matrix is None or value is None else pair_sum(w*mid,np.array(matrix.correlation))/den
        bid, bid_flags = proxy(w,asks,index[0])[3:]
        ask, ask_flags = proxy(w,bids,index[2])[3:]
        equal, equal_flags = proxy(np.full(len(w),1/len(w)),mid,index[1])[3:]
        terms.append(Term(**fields,diagonal=diagonal,cross=cross,denominator=den,raw=value,flags=flags,
                          weighted_iv=fsum(w*mid),implied=None if flags else value,matched_realized=matched,
                          spread=None if flags or matched is None else value-matched,
                          bid_scenario=bid,ask_scenario=ask,equal_weight=equal,sectors=tuple(sectors),
                          bid_flags=bid_flags,ask_flags=ask_flags,equal_flags=equal_flags))
    return tuple(terms)
