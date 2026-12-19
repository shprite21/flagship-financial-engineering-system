"""Synthetic close panels, never used by the snapshot or an execution route."""
from datetime import timedelta
from math import erf, exp, sqrt
from typing import Literal

import numpy as np
from pydantic import Field, model_validator
from scipy.special import erf as normal_premium

from data.index_chain import Instant, Price, Record
from data.variance_sessions import NAMES, TOTAL, WEIGHT, close_time

Scenario = Literal["complete", "late"]
CLOCK = timedelta(seconds=1)
SEED = 73483


class Stock(Record):
    opening: Price
    high: Price
    low: Price
    close: Price
    volume: int = Field(gt=0)
    future: Price | None
    call: Price | None

    @model_validator(mode="after")
    def valid(self):
        if not self.low <= min(self.opening, self.close) <= max(self.opening, self.close) <= self.high:
            raise ValueError("Invalid stock range")
        if self.call is not None and self.call >= 1:
            raise ValueError("Invalid stock call")
        return self


class Panel(Record):
    number: int = Field(ge=1, le=TOTAL)
    end: Instant
    event: Instant
    received: Instant
    expiry: Instant
    previous: Price
    opening: Price
    high: Price
    low: Price
    close: Price
    future: Price
    call: Price = Field(lt=1)
    ce_oi: int = Field(gt=0)
    pe_oi: int = Field(ge=0)
    stocks: tuple[Stock, ...] = Field(min_length=50, max_length=50)

    @model_validator(mode="after")
    def valid(self):
        if (self.end != close_time(self.number) or self.expiry != close_time(self.number+1)
                or self.event != self.end-CLOCK or not self.event <= self.received <= self.end):
            raise ValueError("Invalid close or option clock")
        if not self.low <= min(self.opening, self.close) <= max(self.opening, self.close) <= self.high:
            raise ValueError("Invalid index range")
        return self


def generate(scenario: Scenario):
    """Only draw the next observation after the caller has frozen today's estimates."""
    if scenario not in ("complete", "late"):
        raise ValueError("Unknown panel")
    rng = np.random.default_rng(SEED)
    level, state = 25000., 0.
    stocks = np.full(50, 100.)
    shape = np.sqrt(np.array([.2]+[.8/6]*6))[:, None]
    for number in range(1, TOTAL+1):
        state = .91*state+.14*rng.normal()
        scale = .015*exp(state)
        moves = scale*shape*(.6*rng.normal(size=(7, 1))+.8*rng.normal(size=(7, 50)))
        relative = np.exp(moves.cumsum(axis=0))
        index = level*(relative@WEIGHT)
        paths = stocks*relative
        volume = rng.integers(5000, 100000, 50)
        carry = .0002+.001*rng.normal()
        futures = paths[-1]*(1+carry+.002*rng.normal(size=50))
        premiums = normal_premium(scale*np.exp(.06+.09*rng.normal(size=50))/sqrt(8))
        members = tuple(Stock(opening=float(paths[0, j]), high=float(paths[:, j].max()),
                              low=float(paths[:, j].min()), close=float(paths[-1, j]), volume=int(volume[j]),
                              future=None if scenario=="late" and j==0 and number%13==0 else float(futures[j]),
                              call=None if scenario=="late" and j==0 and number%8==0 else float(premiums[j]))
                        for j in range(len(NAMES)-1))
        end = close_time(number)
        yield Panel(number=number, end=end, event=end-CLOCK, received=end-timedelta(milliseconds=100),
                    expiry=close_time(number+1), previous=level, opening=float(index[0]), high=float(max(index)),
                    low=float(min(index)), close=float(index[-1]), future=float(index[-1]*(1+carry)),
                    call=erf(.62*scale*exp(.05+.08*rng.normal())/sqrt(8)),
                    ce_oi=int(rng.integers(3000, 10000)), pe_oi=int(rng.integers(3000, 10000)),
                    stocks=members)
        level, stocks = float(index[-1]), paths[-1]
