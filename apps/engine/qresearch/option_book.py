"""Dated European quotes and a paired next-event delta/gamma hedge experiment."""
from datetime import date
from math import exp
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy.special import ndtr

from .option_methods import MethodsConfig, implied
from .options import values


class Quote(BaseModel):
    model_config = ConfigDict(extra="forbid",allow_inf_nan=False)
    expiry: date
    strike: float = Field(gt=0,le=1e6)
    side: Literal["call","put"]
    bid: float = Field(ge=0)
    ask: float = Field(gt=0)
    contracts: int = Field(0,ge=-10000,le=10000)


class BookConfig(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    as_of: date = date(2025,1,2)
    spot: float = Field(100,gt=0,le=1e6)
    rate: float = Field(.03,ge=-.2,le=1)
    multiplier: int = Field(100,ge=1,le=10000)
    source: str = Field("Illustrative European option quotes",min_length=1,max_length=200)
    synthetic: bool = True
    quotes: list[Quote] = Field(default_factory=lambda:[
        Quote(expiry=date(2025,7,3),strike=k,side="call",bid=b,ask=b+.2,contracts=n)
        for k,b,n in [(90,12.6,1),(100,6.3,-2),(110,2.7,1)]],min_length=1,max_length=1000)

    @model_validator(mode="after")
    def consistent(self):
        if not self.synthetic and self.source.startswith("Illustrative"):
            raise ValueError("Identify the historical quote source")
        keys=[(q.expiry,q.side,q.strike) for q in self.quotes]
        if len(set(keys))!=len(keys) or any(q.ask<q.bid or q.expiry<=self.as_of for q in self.quotes):
            raise ValueError("Require unique dated contracts with positive maturity and uncrossed quotes")
        return self


def option_book(c,cancel=lambda:False,progress=lambda *_:None):
    rows,smiles = [],{}
    totals=dict(mark=0.,delta=0.,gamma=0.,vega=0.,theta=0.,rho=0.)
    missing=False
    for i,q in enumerate(sorted(c.quotes,key=lambda q:(q.expiry,q.side,q.strike))):
        if cancel():
            raise InterruptedError()
        time=(q.expiry-c.as_of).days/365
        cfg=MethodsConfig.model_construct(spot=c.spot,strike=q.strike,maturity_years=time,rate=c.rate,option_type=q.side)
        mid=(q.bid+q.ask)/2
        vol={}
        for key,premium in (("bid_iv",q.bid),("mid_iv",mid),("ask_iv",q.ask)):
            try:
                vol[key]=implied(cfg,premium)
            except ValueError:
                vol[key]=None
        units=q.contracts*c.multiplier
        row=dict(expiry=q.expiry.isoformat(),years=time,side=q.side,strike=q.strike,quantity=q.contracts,
                 bid=q.bid,ask=q.ask,mid=mid,**vol)
        totals["mark"]+=units*mid
        if vol["mid_iv"] is None or vol["mid_iv"]==0:
            missing=missing or units!=0
        else:
            v=values(c.spot,q.strike,time,c.rate,vol["mid_iv"],q.side)
            for key in ("delta","gamma","vega","theta","rho"):
                totals[key]+=units*v[key]
        rows.append(row)
        smiles.setdefault((row["expiry"],q.side),[]).append(row)
        progress(i+1,len(c.quotes))
    if missing:
        for key in ("delta","gamma","vega","theta","rho"):
            totals[key]=None
    sections={"Book":{"metrics":totals,"quote_nodes":rows}}
    charts=[]
    for (expiry,side),nodes in smiles.items():
        section=expiry+" "+side
        violations=[]
        slopes=np.diff([v["mid"] for v in nodes])/np.diff([v["strike"] for v in nodes])
        discount=exp(-c.rate*nodes[0]["years"])
        lo,hi=(-discount,0) if side=="call" else (0,discount)
        for i,slope in enumerate(slopes):
            if not lo-1e-10<=slope<=hi+1e-10 or (i and slope<slopes[i-1]-1e-10):
                violations.append(dict(strike=nodes[i]["strike"],next_strike=nodes[i+1]["strike"],slope=float(slope)))
        sections[section]=dict(smile=nodes,vertical_or_convexity_violations=violations)
        charts.append(dict(section=section,table="smile",keys=["bid_iv","mid_iv","ask_iv"],x="strike",label=section+" implied volatility"))
    return dict(name=("SYNTHETIC · " if c.synthetic else "")+"European option quote surface",synthetic=c.synthetic,
                source=c.source,results=sections,charts=charts,
                limitations=["One underlying, simultaneous user-supplied European quotes, constant continuous rate, zero dividends, ACT/365. Missing implied volatilities are kept. The surface consists of observed nodes, with separate slices by expiry and side. No extrapolation.",
                             "Bid and ask inversions bound the model volatility. Vertical and convexity checks use midpoints. A midpoint violation need not be executable at quoted spreads."])


class HedgeConfig(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    seed:int=Field(732,ge=0,le=2**32-1)
    paths:int=Field(512,ge=64,le=2048)
    sessions:int=Field(42,ge=5,le=126)
    volatility:float=Field(.22,ge=.03,le=.9)
    cost_bps:float=Field(5,ge=0,le=100)
    option_fee:float=Field(.5,ge=0,le=20)


def put_marks(spot,strike,time,vol):
    root=vol*np.sqrt(time)
    d1=(np.log(spot/strike)+.5*root**2)/root
    price=strike*ndtr(root-d1)-spot*ndtr(-d1)
    return price,ndtr(d1)-1,np.exp(-.5*d1*d1)/(np.sqrt(2*np.pi)*spot*root)


def hedge_study(c,cancel=lambda:False,progress=lambda *_:None):
    # An existing cash-secured short put book. Its initial liability is marked into NAV.
    rng=np.random.default_rng(c.seed)
    step=c.volatility/np.sqrt(252)
    spots=np.column_stack([np.full(c.paths,100.),100*np.exp(np.cumsum(
        step*rng.standard_normal((c.paths,c.sessions))-.5*step**2,axis=1))])
    metrics,paired={},{}
    for name in ("unhedged","delta","delta_gamma"):
        shares=np.zeros(c.paths,dtype=int)
        contracts=np.zeros(c.paths,dtype=int)
        due_stock=shares.copy()
        due_option=contracts.copy()
        cash=np.full(c.paths,250000.)
        fees=np.zeros(c.paths)
        delta_sq=gamma_sq=0.
        rejected=0
        for i in range(c.sessions+1):
            if cancel():
                raise InterruptedError()
            s=spots[:,i]
            remaining=(c.sessions-i)/252
            hedge,hd,hg=put_marks(s,100,remaining+.25,c.volatility)
            if i<c.sessions:
                liability,ld,lg=put_marks(s,100,remaining,c.volatility)
            else:
                liability=np.maximum(100-s,0)
            # Liquidation at expiry is a scheduled instruction for every path.
            if i==c.sessions:
                due_stock=np.zeros_like(shares)
                due_option=np.zeros_like(contracts)
            ds,dc=due_stock-shares,due_option-contracts
            costs=(abs(ds)*s+100*abs(dc)*hedge)*c.cost_bps/10000+abs(dc)*c.option_fee
            after=cash-ds*s-100*dc*hedge-costs
            reserve=100000.+1.5*np.maximum(-due_stock,0)*s
            valid=(after>=reserve) if i<c.sessions else np.ones(c.paths,dtype=bool)
            rejected+=int(np.sum(~valid & ((dc!=0)|(ds!=0))))
            cash=np.where(valid,after,cash)
            fees+=np.where(valid,costs,0.)
            contracts=np.where(valid,due_option,contracts)
            shares=np.where(valid,due_stock,shares)
            if i==0:
                initial=cash-1000*liability
            if i<c.sessions:
                net_delta=shares+100*contracts*hd-1000*ld
                net_gamma=100*contracts*hg-1000*lg
                delta_sq+=np.mean(net_delta**2)
                gamma_sq+=np.mean(net_gamma**2)
                if name=="delta_gamma":
                    due_option=np.rint(np.clip(np.divide(10*lg,hg,out=np.zeros_like(hg),where=hg>1e-10),0,50)).astype(int)
                if name!="unhedged":
                    due_stock=np.rint(1000*ld-100*due_option*hd).astype(int)
            progress(i+1+len(metrics)*(c.sessions+1),3*(c.sessions+1))
        pnl=cash-1000*liability-initial
        paired[name]=pnl
        metrics[name]=dict(metrics=dict(mean_pnl=float(pnl.mean()),pnl_sd=float(pnl.std(ddof=1)),
                                        mean_cost=float(fees.mean()),delta_rmse=float(np.sqrt(delta_sq/c.sessions)),
                                        gamma_rmse=float(np.sqrt(gamma_sq/c.sessions)),rejected=rejected))
    change=paired["delta_gamma"]-paired["delta"]
    metrics["Paired comparison"]=dict(metrics=dict(mean_incremental_pnl=float(change.mean()),
                                                     paired_standard_error=float(change.std(ddof=1)/np.sqrt(c.paths))),
                                      path_pnl=[dict(path=i,**{k:float(v[i]) for k,v in paired.items()}) for i in range(c.paths)])
    return dict(name="SYNTHETIC · Delta and delta–gamma hedging",synthetic=True,results=metrics,charts=[],
                limitations=["Ten short European puts with strike 100 and multiplier 100 are endowed at time zero. GBM paths share zero drift and rate, with no dividends. Each policy has 250,000 initial cash before marking its liability.",
                             "Hedge orders use rounded contracts and shares from the preceding session. Additional puts have the same strike and expire one quarter-year later. Protective puts are capped at 50 contracts. Target fills require full short-put strike collateral and 150% cash cover on short shares. Scheduled liquidation and cash settlement occur at target expiry."])
