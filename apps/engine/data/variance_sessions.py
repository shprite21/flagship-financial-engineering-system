"""Fictional weekday sessions and synchronized forward-ATM calls for an offline experiment."""
from datetime import datetime, timedelta, timezone
from math import exp, sqrt
from typing import Literal

import numpy as np
from pydantic import Field, model_validator
from scipy.special import erf

from data.index_chain import Instant, Price, Record
from data.synthetic_breadth import WEIGHTS

Scenario = Literal["complete","late"]
TOTAL=320
START=datetime(2025,9,1,10,tzinfo=timezone.utc)
WEIGHT=np.array(WEIGHTS,dtype=float)/10000
NAMES=("INDEX",)+tuple(f"SIM-{i:02}" for i in range(1,51))
STEP=timedelta(minutes=15)


def close_time(number):
    weeks,day=divmod(number-1,5)
    return START+timedelta(days=weeks*7+day)


class Calls(Record):
    expiry: Instant
    # Units of underlying. Flat zero rates and yield, so each strike equals spot.
    mid: tuple[Price | None,...] = Field(min_length=51,max_length=51)


class Session(Record):
    number: int = Field(ge=1,le=TOTAL)
    end: Instant
    event: Instant
    received: Instant
    marks: tuple[Instant,...] = Field(min_length=26,max_length=26)
    index: tuple[Price,...] = Field(min_length=27,max_length=27)
    members: tuple[Price,...] = Field(min_length=50,max_length=50)
    quote_event: Instant
    quote_received: tuple[Instant | None,...] = Field(min_length=51,max_length=51)
    calls: tuple[Calls,Calls,Calls]

    @model_validator(mode="after")
    def validate_panel(self):
        if self.end!=close_time(self.number) or not self.end-timedelta(seconds=3)<=self.event<=self.received<=self.end:
            raise ValueError("Unexpected index or member clock")
        if self.marks!=tuple(self.event-i*STEP for i in range(25,-1,-1)):
            raise ValueError("Misaligned intraday grid")
        if not self.end-timedelta(seconds=3)<=self.quote_event<=self.end:
            raise ValueError("Stale ATM book")
        period=close_time(self.number+1)-self.end
        for factor,book in zip((.5,1.,1.5),self.calls,strict=True):
            if book.expiry!=self.end+period*factor:
                raise ValueError("Unmatched option expiry")
            for mid,receipt in zip(book.mid,self.quote_received,strict=True):
                if (mid is None)!=(receipt is None) or (receipt and not self.quote_event<=receipt<=self.end):
                    raise ValueError("Quote not eligible by decision time")
                if mid is not None and mid*1.01>=1:
                    raise ValueError("Invalid normalized premium")
        return self


def generate(scenario: Scenario):
    """One yield per close. Later innovations have not been drawn at the yield."""
    if scenario not in ("complete","late"):
        raise ValueError("Unknown experiment")
    rng=np.random.default_rng(41972)
    stocks=np.full(50,100.)
    level=25000.
    # 20% overnight share and 25 fifteen-minute returns with heavier open and close.
    shape=1+np.linspace(-1,1,25)**2
    clock=np.sqrt(np.r_[.20,.80*shape/shape.sum()])[:,None]
    scales=np.linspace(.84,1.16,50)
    state=link=0.
    for number in range(1,TOTAL+1):
        end=close_time(number)
        state=.93*state+.16*rng.standard_normal()
        link=.85*link+.28*rng.standard_normal()
        rho=.14+.54/(1+exp(-link))
        sigma=.015*exp(state)*scales
        common=rng.standard_normal((26,1))
        private=rng.standard_normal((26,50))
        changes=clock*sigma*(sqrt(rho)*common+sqrt(1-rho)*private)
        relative=np.exp(changes.cumsum(axis=0))
        # Opening weights held through this close, before the next daily reset.
        levels=np.r_[level,level*(relative@WEIGHT)]
        stocks=stocks*relative[-1]
        level=float(levels[-1])
        # Only current state and new observation noise, never a future innovation.
        stock_iv=sigma*np.exp(.045+.08*rng.standard_normal(50))
        exposure=stock_iv*WEIGHT
        diag=exposure@exposure
        index_iv=sqrt(diag+rho*(exposure.sum()**2-diag))*exp(.055*rng.standard_normal())
        term_shape=.035*rng.standard_normal(51)
        missing=scenario=="late" and number%8==0
        receipts=tuple(None if missing and j==1 else end-timedelta(milliseconds=100)
                       for j in range(51))
        maturities=[]
        for factor in (.5,1.,1.5):
            # The inputs are total sigmas. An additive slope perturbs the annualized term structure.
            vols=np.r_[index_iv,stock_iv]*sqrt(factor)*np.exp(term_shape*(factor-1))
            prices=erf(vols/sqrt(8))
            mids=tuple(float(v) if receipts[j] else None for j,v in enumerate(prices))
            maturities.append(Calls(expiry=end+(close_time(number+1)-end)*factor,mid=mids))
        event=end-timedelta(seconds=1)
        yield Session(number=number,end=end,event=event,marks=tuple(event-i*STEP for i in range(25,-1,-1)),
                      received=end-timedelta(milliseconds=600),index=tuple(levels),members=tuple(stocks),
                      quote_event=end-timedelta(milliseconds=250),quote_received=receipts,calls=tuple(maturities))
