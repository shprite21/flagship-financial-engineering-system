"""Offline European option P&L bridge: exact repricing, market residual and costs."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from itertools import combinations
from math import factorial, fsum
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from data.index_chain import Identifier, Instant, Price, Record
from evidence.json_cli import remove_record_terminator
from evidence.storage import canonical, digest
from qresearch import index_options
from qresearch.index_options import european

YEAR = 365*86400
FACTORS = ("spot","remaining_years","iv","rate","dividend")
MODEL_FILES = (Path(__file__),Path(index_options.__file__),Path(index_options.__file__).with_name("options.py"))


class Mark(Record):
    as_of: Instant
    spot: Price
    iv: float = Field(gt=0,le=5)
    rate: float = Field(ge=-.2,le=1)
    dividend: float = Field(ge=-.2,le=1)
    bid: Price
    ask: Price

    @model_validator(mode="after")
    def uncrossed(self):
        if self.bid >= self.ask:
            raise ValueError("Positive uncrossed two-sided quote required")
        return self


class Request(Record):
    underlying: Literal["NIFTY50"] = "NIFTY50"
    classification: Literal["synthetic-scenario"] = "synthetic-scenario"
    contract: Identifier
    side: Literal["CE","PE"]
    strike: Price
    expiry: Instant
    lots: int = Field(gt=0,le=100)
    lot_size: int = Field(gt=0,le=10000)
    multiplier: int = Field(default=1,gt=0,le=100)
    tick: Price
    entry: Mark
    exit: Mark
    fee_per_side_inr: float = Field(default=20.,ge=0,le=10000)
    adverse_ticks_per_side: int = Field(default=1,ge=0,le=50)

    @model_validator(mode="after")
    def domain(self):
        if not self.entry.as_of < self.exit.as_of < self.expiry or self.expiry-self.entry.as_of > timedelta(days=3650):
            raise ValueError("Use two increasing marks strictly before expiry")
        tick=Decimal(str(self.tick))
        if any(Decimal(str(p)) % tick for row in (self.entry,self.exit) for p in (row.bid,row.ask)):
            raise ValueError("Quotes must align with the explicit tick")
        return self


def vector(mark,expiry):
    return (mark.spot,(expiry-mark.as_of).total_seconds()/YEAR,mark.iv,mark.rate,mark.dividend)


def model(req, v):
    s,t,iv,r,q=v
    return european(s,req.strike,t,r,iv,req.side,dividend=q)


def shapley(before,after,reprice):
    """Exact symmetric allocation of finite repricing effects, including interactions."""
    n=len(FACTORS)
    if len(before)!=n or len(after)!=n:
        raise ValueError("Repricing requires the five declared factors")
    prices={}
    for mask in range(1<<n):
        prices[mask]=reprice(tuple(after[i] if mask >> i & 1 else before[i] for i in range(n)))
    contributions={}
    for i,k in enumerate(FACTORS):
        other=tuple(k for k in range(n) if k!=i)
        impacts=[]
        for size in range(n):
            w=factorial(size)*factorial(n-size-1)/factorial(n)
            for ids in combinations(other,size):
                mask=sum(1<<j for j in ids)
                impacts.append(w*(prices[mask | (1<<i)]-prices[mask]))
        contributions[k]=fsum(impacts)
    return contributions,prices[0],prices[(1<<n)-1]


def evaluate(req):
    before,after=vector(req.entry,req.expiry),vector(req.exit,req.expiry)
    units=req.lots*req.lot_size*req.multiplier
    marginal=model(req,before)
    effects,p0,p1=shapley(before,after,lambda v:model(req,v).price)
    entry_mid=(req.entry.ask+req.entry.bid)/2
    exit_mid=(req.exit.ask+req.exit.bid)/2
    # Quotes and cash are exact in decimal price units; model terms are floating point.
    gross=(Decimal(str(req.exit.bid))-Decimal(str(req.entry.ask)))*units
    ordinary=gross-2*Decimal(str(req.fee_per_side_inr))
    stress=(req.adverse_ticks_per_side*Decimal(str(req.tick))*units)
    # A modeled bid cannot go below zero. The exit adverse adjustment is capped
    # at the full bid and no imaginary negative option sale is credited.
    stress_total=stress+min(stress,Decimal(str(req.exit.bid))*units)
    market_adjustment=((exit_mid-p1)-(entry_mid-p0))*units
    buy_spread=(entry_mid-req.entry.ask)*units
    sell_spread=(req.exit.bid-exit_mid)*units
    greeks=dict(delta=marginal.delta*(after[0]-before[0]),
        gamma=None if marginal.gamma is None else .5*marginal.gamma*(after[0]-before[0])**2,
        theta=None if marginal.theta_day is None else marginal.theta_day*(req.exit.as_of-req.entry.as_of).total_seconds()/86400,
        vega=None if marginal.vega_pct is None else marginal.vega_pct*(after[2]-before[2])*100,
        rho=None if marginal.rho_pct is None else marginal.rho_pct*(after[3]-before[3])*100)
    approx=fsum(greeks.values()) if all(x is not None for x in greeks.values()) else None
    effects={k:v*units for k,v in effects.items()}
    net_components={**effects,"market_residual_change":market_adjustment,
                    "entry_half_spread":buy_spread,"exit_half_spread":sell_spread,
                    "fees":-2*req.fee_per_side_inr}
    if abs(fsum(net_components.values())-float(ordinary)) > max(1e-7,1e-12*units*max(req.entry.spot,req.exit.spot)):
        raise ValueError("Attribution does not reconcile")
    body=dict(schema=1,classification=req.classification,execution="disabled",signal="NO SIGNAL",
        source={p.name:digest(p.read_bytes()) for p in MODEL_FILES},input=req.model_dump(mode="json"),
        units=units,model_unit_entry=p0,model_unit_exit=p1,market_mid_entry=entry_mid,market_mid_exit=exit_mid,
        lambda_market_mid=marginal.delta*req.entry.spot/entry_mid,
        lambda_model=None if p0<req.tick else marginal.delta*req.entry.spot/p0,
        model_change_inr=(p1-p0)*units,quote_side_gross_inr=float(gross),
        net_inr=float(ordinary),extra_adverse_cost_inr=float(stress_total),
        stressed_net_inr=float(ordinary-stress_total),net_components_inr=net_components,
        greek_approx_per_unit=greeks,greek_residual_per_unit=None if approx is None else p1-p0-approx,
        limitations=["Synthetic supplied marks; no executable fill, market forecast or signal.",
                     "Exact five-factor Shapley allocation distributes interactions; it is not causal inference.",
                     "Local Greek residual includes dividends, cross terms and higher orders.",
                     "Market residual is mid less model, not proof of mispricing."])
    return dict(id=digest(body),body=body)


def example():
    now=datetime(2026,12,16,5,30,tzinfo=timezone.utc)
    return Request(contract="SIM-NIFTY-CE",side="CE",strike=25000.,expiry=now+timedelta(days=7),lots=1,
                   lot_size=65,tick=.05,entry=Mark(as_of=now,spot=25000.,iv=.2,rate=.06,dividend=.01,bid=150.,ask=151.),
                   exit=Mark(as_of=now+timedelta(minutes=15),spot=25040.,iv=.19,rate=.061,dividend=.0101,bid=162.,ask=164.))


def main():
    import argparse
    import json
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--example",action="store_true")
    modes.add_argument("--input",type=Path)
    modes.add_argument("--verify",type=Path)
    args=parser.parse_args()
    try:
        if args.example:
            print(canonical(evaluate(example())))
            return
        with (args.input or args.verify).open("rb") as f:
            raw=f.read(65_537)
        if len(raw)>65_536:
            raise ValueError("Oversized bridge input")
        if args.input:
            print(canonical(evaluate(Request.model_validate_json(raw))))
        else:
            data=json.loads(raw)
            actual=evaluate(Request.model_validate_json(canonical(data["body"]["input"])))
            if canonical(actual).encode() != remove_record_terminator(raw):
                raise ValueError("Artifact or source no longer matches")
            print(canonical(dict(id=data["id"],verified=True,execution="disabled")))
    except (OSError, TypeError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__=="__main__":
    main()
