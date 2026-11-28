"""Causal state-space forecasts and a vintage-aligned macro exposure rule."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.optimize import minimize_scalar

from .equity_account import ACCOUNT_LIMITATIONS, AccountConfig, simulate_account
from .macro import MacroConfig, _instant, _observations


class KalmanConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    history_id: str = ""
    asset: str = ""
    evaluation: int = Field(126, ge=20, le=756)


def local_level_step(level, filtered_variance, process_variance, noise_variance, actual):
    predicted_variance = filtered_variance + process_variance
    innovation_variance = predicted_variance + noise_variance
    innovation = actual - level
    gain = predicted_variance / innovation_variance
    return level + gain*innovation, noise_variance*gain, innovation, innovation_variance


def kalman_compare(config, history, frame, cancel=lambda:False, progress=lambda *_:None):
    asset = config.asset or history["assets"][0]
    if asset not in history["assets"] or len(frame) < config.evaluation+60:
        raise ValueError("Select an asset and supply at least 60 formation closes before evaluation")
    dates = frame.date.astype(str).tolist()
    prices = np.log(frame[asset].to_numpy(float))
    split = len(prices)-config.evaluation
    training = prices[:split]
    if np.ptp(training) < 1e-12:
        raise ValueError("Cannot estimate a local-level filter from constant formation prices")

    def estimate(log_ratio):
        # Set measurement noise to one, then profile the common variance scale.
        q = np.exp(log_ratio)
        level, variance = training[0], 1.
        standardized = logdet = 0.
        for actual in training[1:]:
            level, variance, error, predictive = local_level_step(level,variance,q,1.,actual)
            standardized += error**2 / predictive
            logdet += np.log(predictive)
        noise = standardized/(len(training)-1)
        return (len(training)-1)*np.log(noise)+logdet, level, variance*noise, q*noise, noise

    optimum = minimize_scalar(lambda x:estimate(x)[0], bounds=(-12,12),method="bounded")
    if not optimum.success:
        raise ValueError("Local-level variance estimation did not converge")
    _, level, variance, process, noise = estimate(optimum.x)
    rows = []
    for i in range(split,len(prices)):
        if cancel():
            raise InterruptedError()
        prior = level
        level,variance,error,predictive = local_level_step(level,variance,process,noise,prices[i])
        rows.append(dict(date=dates[i],information_through=dates[i-1],actual=float(prices[i]),
                         kalman=float(prior),previous_close=float(prices[i-1]),filtered_close=float(level),
                         innovation_z=float(error/np.sqrt(predictive))))
        progress(i-split+1,config.evaluation)
    metrics = {f"{name}_rmse":float(np.sqrt(np.mean([(r["actual"]-r[name])**2 for r in rows])))
               for name in ("kalman","previous_close")}
    metrics.update(process_variance=float(process), observation_variance=float(noise))
    return dict(name=("SYNTHETIC · " if history["synthetic"] else "")+"Kalman local-level forecasts",
                synthetic=history["synthetic"], results={"Forecasts":{"metrics":metrics,"observations":rows}},
                charts=[dict(section="Forecasts",table="observations",x="date",keys=["actual","kalman","previous_close"],
                             label=asset+" · one-session log price forecasts")],
                limitations=["Independent Gaussian innovations and a drifting log price level. A bounded profile likelihood estimates both variances on formation closes. Conditional updates begin after scoring each subsequent forecast."])


class MacroAllocationConfig(AccountConfig):
    history_id: str = ""
    macro_result_id: str = ""
    max_release_age: int = Field(100, ge=7, le=366)
    change_threshold: float = Field(0., ge=-1000, le=1000)
    risk_on: float = Field(.8, gt=0, le=.95)
    defensive: float = Field(.4, ge=0, le=.95)


def macro_targets(dates, vintages, capture_at, max_age):
    """A conservative midnight UTC decision uses only completed Chicago vintage days."""
    zone = ZoneInfo("America/Chicago")
    periods = sorted(vintages,reverse=True)
    output = []
    for label in dates:
        decision = datetime.combine(datetime.fromisoformat(label).date(),time.min,timezone.utc)
        cutoff = (decision.astimezone(zone).date()-timedelta(days=1)).isoformat()
        selected = []
        if decision <= capture_at:
            for period in periods:
                if period > cutoff:
                    continue
                for first,last,value in reversed(vintages[period]):
                    if first <= cutoff <= last:
                        selected.append((period,first,value))
                        break
                if len(selected)==2:
                    break
        if (len(selected)!=2 or any(v[2] is None for v in selected)
                or (datetime.fromisoformat(cutoff)-datetime.fromisoformat(selected[0][1])).days > max_age):
            output.append(dict(date=label,cutoff=cutoff,change=None))
        else:
            output.append(dict(date=label,cutoff=cutoff,change=selected[0][2]-selected[1][2],
                               latest_period=selected[0][0],latest_vintage=selected[0][1],
                               preceding_period=selected[1][0],preceding_vintage=selected[1][1]))
    return output


def macro_allocation(config, history, frame, cancel=lambda:False, progress=lambda *_:None, *, archive):
    if config.defensive > config.risk_on or config.risk_on > config.maximum_gross:
        raise ValueError("Use defensive ≤ risk-on exposure ≤ maximum gross")
    identity = archive["request"]
    if identity["provider"] != "fred":
        raise ValueError("Choose a saved FRED vintage series for a historical macro rule")
    vintage_config = MacroConfig(provider="fred",series=identity["series"],start=identity["start"],end=identity["end"])
    vintages,_ = _observations(vintage_config,archive)
    assets=history["assets"]
    prices=frame[assets].to_numpy(float)
    dates=frame.date.astype(str).tolist()
    decisions=macro_targets(dates,vintages,_instant(archive["captured_utc"]),config.max_release_age)
    valid=[i for i,row in enumerate(decisions[:-1]) if row["change"] is not None]
    if not valid or valid[-1]-valid[0]+1 < 30 or len(valid)!=valid[-1]-valid[0]+1:
        raise ValueError("Supply at least 30 contiguous decisions with two recent published observations")
    first,last=valid[0],valid[-1]
    chosen=decisions[first:last+1]
    columns={"constant":np.full(len(chosen),config.risk_on),
             "macro":np.array([config.defensive if r["change"]>config.change_threshold else config.risk_on for r in chosen])}
    wealth=[dict(date=d) for d in dates[first:last+2]]
    results={}
    for name,series in columns.items():
        weights=np.zeros((len(dates),1,len(assets)))
        weights[first:last+1,0,:]=series[:,None]/len(assets)
        account=simulate_account(prices,dates,weights,[name],assets,config,start=first,stop=last+1,cancel=cancel)
        results[name]=dict(metrics=account["metrics"])
        for row,value in zip(wealth,account["equity"]):
            row[name]=value["equity"]
    for row,allocation in zip(chosen,columns["macro"]):
        row["risky_weight"]=float(allocation)
    progress(1,1)
    results["Macro rule"]=dict(decisions=chosen,wealth=wealth)
    return dict(name=("SYNTHETIC · " if history["synthetic"] else "")+"Macro-conditioned exposure",
                synthetic=history["synthetic"],currency=history["currency"],series=identity["series"],results=results,
                charts=[dict(section="Macro rule",table="wealth",keys=["constant","macro"],x="date",
                             label="Net wealth · constant and macro-conditioned exposure")],
                limitations=ACCOUNT_LIMITATIONS+["A larger latest-minus-previous indicator triggers defensive exposure. Configure the indicator, sign interpretation and threshold before scoring. The two policies share the largest strictly contiguous eligible interval."])
