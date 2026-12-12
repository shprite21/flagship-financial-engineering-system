"""Seeded monthly universe experiment with explicit IPO and delisting months."""
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field


class SurvivorshipConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    securities: int = Field(2000, ge=10, le=4000)
    years: int = Field(5, ge=1, le=12)
    seeds: int = Field(5, ge=1, le=12)
    first_seed: int = Field(42, ge=0, le=2**32-16)
    annual_failure_probability: float = Field(.04, ge=0, le=1)
    annual_drift: float = Field(.04, ge=-.5, le=.5)
    annual_volatility: float = Field(.25, ge=0, le=1)
    correlation: float = Field(.25, ge=0, le=1)
    shocks: Literal["normal", "student_t5"] = "normal"


def simulate(config, seed, cancel):
    rng = np.random.default_rng(seed)
    n, periods = config.securities, 12*config.years
    # Half the issuers already trade at inception. The remainder enter before a later return.
    entry = rng.integers(1, periods, n)
    entry[:n//2] = 0
    alive = np.zeros(n, dtype=bool)
    eligible = np.empty((periods,n), dtype=bool)
    returns = np.zeros((periods,n))
    failures = np.zeros((periods,n), dtype=bool)
    capital = np.ones(n)
    hazard = 1 - (1-config.annual_failure_probability)**(1/12)
    for t in range(periods):
        if cancel():
            raise InterruptedError()
        alive |= entry == t
        eligible[t] = alive
        if config.shocks == "normal":
            shock = rng.standard_normal(n+1)
        else:
            shock = rng.standard_t(5, n+1)*np.sqrt(3/5)
        innovation = np.sqrt(config.correlation)*shock[0] + np.sqrt(1-config.correlation)*shock[1:]
        gross = np.exp(config.annual_drift/12 + config.annual_volatility*innovation/np.sqrt(12))
        failed = alive & (rng.random(n) < hazard)
        failures[t] = failed
        gross[failed] = 0
        returns[t,alive] = gross[alive]-1
        capital[alive] *= gross[alive]
        alive &= ~failed
    survivors = np.flatnonzero(alive)
    # Equal issue capital at IPO. Ties break by persistent issuer ID.
    leaders = survivors[np.argsort(-capital[survivors], kind="stable")[:max(1,len(survivors)//4)]]
    current = np.zeros(n, dtype=bool)
    current[leaders] = True
    masks = {"point_in_time": eligible, "final_survivors": eligible & alive, "final_index": eligible & current}
    summary, paths = [], {}
    for method, mask in masks.items():
        count = mask.sum(axis=1)
        # Equal-weight positions held before the month's shocks, cash earns zero.
        portfolio = (returns*mask).sum(axis=1) / np.maximum(count,1)
        nav = np.r_[1., np.cumprod(1+portfolio)]
        # Once bankrupt the portfolio cannot finance subsequent entries.
        funded = nav[:-1] > 0
        observed = portfolio[funded]
        volatility = observed.std(ddof=1)*np.sqrt(12) if len(observed)>1 else None
        sharpe = 12*observed.mean()/volatility if volatility and volatility > 1e-12 else None
        loss = (failures & mask).sum(axis=1) / np.maximum(count,1)
        summary.append(dict(seed=seed,method=method,total_return=float(nav[-1]-1),
            annualized_return=float(nav[-1]**(1/config.years)-1),
            annualized_volatility=float(volatility) if volatility is not None else None,
            sharpe=float(sharpe) if sharpe is not None else None,
            max_drawdown=float(np.min(nav/np.maximum.accumulate(nav)-1)),
            delistings=int((failures & mask).sum()), delisting_loss_initial_capital=float(nav[:-1]@loss),
            initial_universe=int(count[0]), final_pre_return_universe=int(count[-1]),
            terminal_members=int(len(leaders) if method=="final_index" else len(survivors)),
            empty_months=int((count==0).sum())))
        paths[method] = nav
        paths[method+"_eligible"] = np.r_[count[0],count]
    paths["failures"] = np.r_[0, failures.sum(axis=1)]
    base = summary[0]["total_return"]
    for row in summary:
        row["return_difference_from_point_in_time"] = row["total_return"]-base
    return summary, paths


def survivorship_lab(config, cancel=lambda:False, progress=lambda *_:None):
    trials = []
    for i in range(config.seeds):
        summary, paths = simulate(config, config.first_seed+i, cancel)
        trials.extend(summary)
        if i == 0:
            curves = [dict(month=t, **{k:float(paths[k][t]) for k in ("point_in_time","final_survivors","final_index")})
                      for t in range(config.years*12+1)]
            counts = [dict(month=t, failures=int(paths["failures"][t]), **{k:int(v[t]) for k,v in paths.items() if k.endswith("_eligible")})
                      for t in range(1,config.years*12+1)]
        progress(i+1, config.seeds)
    return dict(name="Synthetic survivorship bias laboratory",synthetic=True,
        results={"Universe comparisons":{"trials":trials}, "First seed":{"wealth":curves,"eligibility":counts}},
        charts=[dict(section="First seed",table="wealth",keys=["point_in_time","final_survivors","final_index"],
                     x="month",label="Wealth per initial unit · first seed")],
        limitations=["Artificial monthly dates, equal monthly rebalancing, no fees or cash interest. Issuers share the same return law. Drift and volatility describe pre-default log shocks.",
                     "Failures lose the full investment. The final index holds the top quarter of surviving issuers by terminal capitalization, after their IPO. Both retrospective portfolios use future information.",
                     "A path with zero eligible names holds cash. An account that loses all its wealth cannot reinvest. Risk statistics use funded monthly returns and a zero risk-free rate."])
