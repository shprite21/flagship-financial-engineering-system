"""Cross-sectional price-factor validation and purged ridge forecasts."""
import csv
from datetime import date
from io import StringIO

import numpy as np
from pydantic import Field
from scipy.stats import rankdata

from .equity_account import ACCOUNT_LIMITATIONS, AccountConfig, simulate_account


class FactorConfig(AccountConfig):
    history_id: str = ""
    train_sessions: int = Field(126, ge=60, le=504)
    refit_every: int = Field(21, ge=10, le=126)
    horizon: int = Field(5, ge=1, le=21)
    embargo: int = Field(5, ge=0, le=30)
    ridge: float = Field(.1, ge=.001, le=10)
    published_signals_csv: str = Field("", max_length=1_000_000)
    publication_max_age: int = Field(180, ge=1, le=730)


FACTORS = ("momentum", "reversal", "low_volatility")
PUBLISHED_FACTORS = ("value", "quality", "size", "liquidity", "carry")


def published_ranks(raw, names, dates, start, max_age):
    """Select the latest available economic period before the signal's UTC date."""
    reader = csv.DictReader(StringIO(raw))
    if reader.fieldnames != ["asset", "factor", "period_end", "published_utc_date", "value"]:
        raise ValueError("Use asset,factor,period_end,published_utc_date,value as the CSV header")
    records = {}
    seen = set()
    for row in reader:
        asset, factor = row["asset"], row["factor"]
        if None in row or asset not in names or factor not in PUBLISHED_FACTORS:
            raise ValueError("Published factors must name a selected asset and supported factor")
        try:
            period = date.fromisoformat(row["period_end"])
            publication = date.fromisoformat(row["published_utc_date"])
            value = float(row["value"])
        except (ValueError, TypeError) as exc:
            raise ValueError("Published factor rows require ISO dates and a finite value") from exc
        key = (asset, factor, period, publication)
        if (period.isoformat() != row["period_end"] or publication.isoformat() != row["published_utc_date"]
                or period > publication or not np.isfinite(value) or key in seen):
            raise ValueError("Invalid or duplicate published factor vintage")
        seen.add(key)
        records.setdefault((factor, asset), []).append((publication, period, value))
    factors = tuple(f for f in PUBLISHED_FACTORS if any((f,a) in records for a in names))
    if not factors:
        raise ValueError("No published factors supplied")
    out = np.zeros((len(dates), len(names), len(factors)))
    decisions = [date.fromisoformat(raw_day) for raw_day in dates]
    for j, factor in enumerate(factors):
        for k, asset in enumerate(names):
            vintages = iter(sorted(records.get((factor, asset), [])))
            candidate = next(vintages, None)
            chosen = None
            for i in range(start, len(dates)-1):
                decision = decisions[i]
                while candidate and candidate[0] < decision:
                    if chosen is None or candidate[1] >= chosen[1]:
                        chosen = candidate
                    candidate = next(vintages, None)
                if chosen is None or (decision-chosen[0]).days > max_age:
                    raise ValueError(f"No recent published {factor} for {asset} before {decision}")
                out[i,k,j] = chosen[2]
    ranks = rankdata(out, axis=1)
    variation = ranks.std(axis=1, keepdims=True)
    return factors, (ranks-ranks.mean(axis=1,keepdims=True))/np.where(variation>0,variation,1.)


def features(prices):
    """Rank at each close only. Ties share ranks. Constant features carry zero exposure."""
    out = np.zeros((len(prices), prices.shape[1], len(FACTORS)))
    simple = prices[1:] / prices[:-1] - 1
    for i in range(63, len(prices)):
        raw = np.stack((prices[i-5]/prices[i-63]-1, 1-prices[i]/prices[i-5],
                        -simple[i-20:i].std(axis=0, ddof=1)), axis=1)
        ranks = rankdata(raw,axis=0)
        scale = ranks.std(axis=0)
        out[i] = (ranks-ranks.mean(axis=0))/np.where(scale>0,scale,1.)
    return out


def association(x,y):
    a,b = x-x.mean(), y-y.mean()
    divisor = np.linalg.norm(a)*np.linalg.norm(b)
    return float(a@b/divisor) if divisor > 1e-14 else None


def selection(score):
    # Keep ties at the cutoff together. A constant score becomes the neutral benchmark.
    count = max(1,len(score)//3)
    winners = score >= np.sort(score)[-count]
    return winners/winners.sum()


def factor_study(c, history, frame, cancel=lambda:False, progress=lambda *_:None):
    assets = history["assets"]
    prices = frame[assets].to_numpy(float)
    dates = frame.date.astype(str).tolist()
    n, count = prices.shape
    first = 63+c.train_sessions+c.horizon+c.embargo
    if count < 4 or n < first+30 or n > 3000:
        raise ValueError("Use 4–12 assets, at least 30 test sessions after factor formation and at most 3,000 prices")
    x = features(prices)
    factor_names = FACTORS
    if c.published_signals_csv:
        additional, values = published_ranks(c.published_signals_csv, assets, dates, 63, c.publication_max_age)
        factor_names += additional
        x = np.concatenate((x, values), axis=2)
    # Features at i → target units at close i+1 → realized return to close i+1+h.
    labels = prices[1+c.horizon:]/prices[1:-c.horizon]-1
    targets = {name:np.zeros((n,1,count)) for name in ("equal","momentum","ridge")}
    comparisons, coefficients, decay = [], [], []
    cross_sectional, exposures = [], []
    associations = {}
    prev = {}
    exposure = min(.9, c.maximum_gross)
    for i in range(first, n-1):
        if cancel():
            raise InterruptedError()
        if (i-first)%c.refit_every == 0:
            end = i-c.horizon-c.embargo  # Exclusive: last label matures at i-embargo.
            xx = x[end-c.train_sessions:end].reshape(-1,len(factor_names))
            yy = labels[end-c.train_sessions:end]
            yy = (yy-yy.mean(axis=1,keepdims=True)).ravel()
            beta = np.linalg.solve(xx.T@xx/len(yy)+np.eye(len(factor_names))*c.ridge,xx.T@yy/len(yy))
            coefficients.append(dict(decision=dates[i],last_training_signal=dates[end-1],
                                     last_training_outcome=dates[end+c.horizon],
                                     **dict(zip(factor_names,beta.tolist()))))
        scores = {f:x[i,:,j] for j,f in enumerate(factor_names)}
        scores["ridge"] = x[i]@beta
        weights = {name:selection(score) for name,score in scores.items()}
        targets["equal"][i,0] = exposure/count
        for name in ("momentum","ridge"):
            targets[name][i,0] = exposure*weights[name]
            exposures.append(dict(decision=dates[i],policy=name,
                                  **dict(zip(factor_names,(targets[name][i,0] @ x[i]).tolist()))))
        for horizon in sorted({1,c.horizon,21}):
            if i+1+horizon >= n:
                continue
            realized = prices[i+1+horizon]/prices[i+1]-1
            if horizon==c.horizon and count>len(factor_names)+1:
                model=np.column_stack([np.ones(count),x[i]])
                coefficients_ols, _, rank, _=np.linalg.lstsq(model,realized,rcond=None)
                if rank==model.shape[1]:
                    cross_sectional.append(dict(decision=dates[i],outcome=dates[i+1+horizon],
                                                **dict(zip(factor_names,coefficients_ols[1:].tolist()))))
            for name,score in scores.items():
                rank_ic = association(rankdata(score),rankdata(realized))
                ic = association(score,realized)
                top_bottom = float((weights[name]-selection(-score))@realized)
                associations.setdefault((name,horizon), []).append((ic,rank_ic,top_bottom))
                if horizon==c.horizon:
                    comparisons.append(dict(decision=dates[i],entry=dates[i+1],outcome=dates[i+1+horizon],
                                            factor=name, ic=ic,rank_ic=rank_ic,top_minus_bottom=top_bottom,
                                            selection_turnover=float(np.abs(weights[name]-prev[name]).sum()/2)
                                            if name in prev else None))
        prev=weights
        if (i-first)%32==0:
            progress(i-first,n-first)
    for (name,horizon), rows in associations.items():
        def average(idx):
            values = [row[idx] for row in rows if row[idx] is not None]
            return float(np.mean(values)) if values else None
        decay.append(dict(factor=name, horizon=horizon, labels=len(rows),
                          valid_rank_ic=sum(r[1] is not None for r in rows),
                          mean_ic=average(0),mean_rank_ic=average(1), mean_top_minus_bottom=average(2)))
    outcomes = {}
    wealth = [dict(date=d) for d in dates[first:]]
    for name,t in targets.items():
        result=simulate_account(prices,dates,t,[name],assets,c,start=first,cancel=cancel)
        outcomes[name]=dict(metrics=result["metrics"])
        for row,equity in zip(wealth,result["equity"]):
            row[name]=equity["equity"]
    stack=x[first:-1].reshape(-1,len(factor_names))
    redundancy=[dict(first=a,second=b,correlation=association(stack[:,j],stack[:,k]))
                for j,a in enumerate(factor_names) for k,b in enumerate(factor_names) if k>j]
    outcomes["Factor evaluation"]=dict(wealth=wealth,decay=decay,observations=comparisons,
                                       coefficients=coefficients,redundancy=redundancy,
                                       cross_sectional_factor_returns=cross_sectional,target_exposures=exposures)
    return dict(name=("SYNTHETIC · " if history["synthetic"] else "")+"Cross-sectional factor validation",
                currency=history["currency"],synthetic=history["synthetic"],results=outcomes,
                charts=[dict(section="Factor evaluation",table="wealth",keys=list(targets),x="date",
                             label="Net portfolio wealth · equal, momentum and purged ridge")],
                limitations=ACCOUNT_LIMITATIONS+["IC and top-minus-bottom spreads summarize overlapping forward labels. These gross spreads exclude costs. The three funded long-only accounts use daily next-close execution and include costs.",
                    "Supplemental scores require dated vintages with a previous UTC publication date. Directions and underlying definitions come from the user's data. Cross-sectional factor-return regressions require full rank and positive residual degrees of freedom."])
