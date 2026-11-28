"""One-session copula risk, lagged co-exceedances and historical basket stress."""
import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field
from scipy.special import ndtr, ndtri, stdtr
from scipy.stats import rankdata

from .risk_simulation import covariance_factor, tail_losses


class TailConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_default=True)
    history_id: str = ""
    as_of: str = Field("", description="Observed closing date in YYYY-MM-DD format. Empty selects the final close.")
    formation: int = Field(504, ge=100, le=1500)
    tail_window: int = Field(60, ge=30, le=252)
    tail_probability: float = Field(.1, ge=.05, le=.2)
    confidence: float = Field(.99, ge=.9, le=.99)
    paths: int = Field(20000, ge=5000, le=100000)
    degrees_freedom: int = Field(4, ge=2, le=30)
    vol_multiplier: float = Field(1.5, ge=1, le=4)
    correlation_blend: float = Field(.35, ge=0, le=1)
    liquidation_bps: float = Field(50., ge=0, le=1000)
    seed: int = Field(602, ge=0, le=2**32-1)


WINDOWS = (("Lehman aftermath", "2008-09-15", "2008-12-31"),
           ("COVID-19 selloff", "2020-02-19", "2020-03-23"),
           ("2022 monetary tightening", "2022-01-03", "2022-12-30"))


def _crises(prices, dates, synthetic):
    rows = []
    for label, first, last in WINDOWS:
        row = dict(scenario=label, start_close=first, end_close=last)
        if synthetic:
            rows.append(dict(**row,status="Unavailable for synthetic data"))
        elif first not in dates or last not in dates:
            rows.append(dict(**row,status="Both endpoint closes are required by the as-of date"))
        else:
            window = prices[dates.index(first):dates.index(last)+1]
            wealth = (window/window[0]).mean(axis=1)
            drawdown = wealth/np.maximum.accumulate(wealth)-1
            rows.append(dict(**row,status="Observed endpoints", observations=len(window), portfolio_return=float(wealth[-1]-1),
                             max_drawdown=float(drawdown.min()), worst_observed_return=float((wealth[1:]/wealth[:-1]-1).min())))
    return rows


def _latent_correlation(logs):
    scores = ndtri((rankdata(logs,method="average",axis=0)-.5)/len(logs))
    active = np.ptp(scores,axis=0)>0
    correlation = np.eye(logs.shape[1])
    if active.sum() > 1:
        correlation[np.ix_(active,active)] = np.corrcoef(scores[:,active],rowvar=False)
    return correlation


def _empirical_inverse(uniforms, sorted_columns):
    n = len(sorted_columns)
    bins = np.clip((n*uniforms).astype(int),0,n-1)
    return sorted_columns[bins,np.arange(sorted_columns.shape[1])]


def _joint_tails(returns, assets, config):
    values = pd.DataFrame(returns)
    thresholds = values.rolling(config.tail_window).quantile(config.tail_probability).shift(1)
    start = max(config.tail_window,len(values)-config.formation)
    if len(values)-start < 2:
        raise ValueError("Supply at least two subsequent returns beyond the rolling tail-threshold window")
    hits = (values.iloc[start:].to_numpy() < thresholds.iloc[start:].to_numpy())
    rows = []
    for i, conditioning in enumerate(assets):
        for j, response in enumerate(assets):
            if i == j:
                continue
            events = hits[:,i]
            same = int(np.count_nonzero(events & hits[:,j]))
            next_day = int(np.count_nonzero(events[:-1] & hits[1:,j]))
            count, lag_count = int(events.sum()), int(events[:-1].sum())
            rows.append(dict(conditioning_asset=conditioning, response_asset=response, sessions=len(hits),
                             conditioning_hits=count, simultaneous_hits=same, contemporaneous_rate=same/count if count else None,
                             eligible_lagged_hits=lag_count, next_session_hits=next_day,
                             next_session_rate=next_day/lag_count if lag_count else None))
    return rows


def tail_study(config, history, frame, cancel=lambda:False, progress=lambda *_:None):
    assets = history["assets"]
    if len(assets)<2:
        raise ValueError("Select two or more assets for dependence analysis")
    labels = frame.date.astype(str).tolist()
    as_of = config.as_of or labels[-1]
    if as_of not in labels:
        raise ValueError("As-of must be an observed close in this frozen history")
    stop = labels.index(as_of)+1
    if stop<=config.formation:
        raise ValueError("Insufficient completed returns at the selected close")
    dates = labels[:stop]
    prices = frame[assets].to_numpy(float)[:stop]
    if not np.isfinite(prices).all() or (prices<=0).any():
        raise ValueError("Tail stress requires finite positive prices")
    logs = np.diff(np.log(prices),axis=0)
    formation = logs[-config.formation:]
    marginal = np.sort(formation,axis=0)
    center = formation.mean(axis=0)
    corr = _latent_correlation(formation)
    rng = np.random.default_rng(config.seed)
    independent = rng.standard_normal((config.paths,len(assets)))
    radial = np.sqrt(rng.chisquare(config.degrees_freedom,config.paths)/config.degrees_freedom)
    rows, curves, adjustments = [], [], []
    for blend in (False,True):
        if cancel():
            raise InterruptedError()
        matrix = corr*(1-config.correlation_blend)+config.correlation_blend if blend else corr
        _,factor,repair = covariance_factor(matrix)
        adjustments.append(float(repair))
        gaussian = independent@factor.T
        for name, uniform in (("Gaussian",ndtr(gaussian)),("Student-t",stdtr(config.degrees_freedom,gaussian/radial[:,None]))):
            sampled = _empirical_inverse(uniform,marginal)
            scenarios = (("Correlation",1.,0.),("Combined",config.vol_multiplier,config.liquidation_bps)) if blend else (
                ("Baseline",1.,0.),("Volatility",config.vol_multiplier,0.),("Liquidation",1.,config.liquidation_bps))
            for scenario, multiplier, bps in scenarios:
                end_value = np.exp(center+multiplier*(sampled-center)).mean(axis=1)
                losses = 1-end_value*(1-bps/10000)
                var,es = tail_losses(losses,config.confidence)
                rows.append(dict(copula=name,scenario=scenario,var_loss=var,expected_shortfall=es,
                                 mean_loss=float(losses.mean()),paths=config.paths))
                if scenario=="Baseline":
                    probabilities = np.array([.5,.75,.9,.95,.975,.99,.995])
                    estimates = np.quantile(losses,probabilities)
                    if not curves:
                        curves = [dict(probability=float(p)) for p in probabilities]
                    for row, estimate in zip(curves,estimates):
                        row[name] = float(estimate)
        progress(int(blend)+1,2)
    section = "Tail dependence"
    return dict(name=("SYNTHETIC · " if history["synthetic"] else "")+"Copula tail stress",synthetic=history["synthetic"],
                history_id=config.history_id,calibration=dict(information_through=as_of,formation_first_close=dates[-config.formation-1],
                    formation_returns=config.formation,assets=assets,latent_correlation=corr.tolist(),
                    baseline_factor_repair=adjustments[0],stress_factor_repair=adjustments[1]),
                results={section:dict(simulations=rows,baseline_quantiles=curves,
                    observed_coexceedances=_joint_tails(logs,assets,config), historical_windows=_crises(prices,dates,history["synthetic"]))},
                charts=[dict(section=section,table="baseline_quantiles",keys=["Gaussian","Student-t"],x="probability",label="One-session modeled loss quantiles")],
                limitations=["Fixed equal-dollar starting basket. Empirical log-return marginals truncate each asset's tail at observed extremes; Student-t changes joint dependence.",
                             "Stress losses are fractions of starting NAV. The liquidation scenario applies a specified haircut to ending gross value. Historical windows are close-to-close buy-and-hold observations on supplied dates.",
                             "Conditional exceedance frequencies use thresholds observable before each return. Sparse counts and survivor selection limit inference."])
