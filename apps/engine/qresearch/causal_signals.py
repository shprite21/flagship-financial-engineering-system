"""Causal state-space forecasts and a vintage-aligned macro exposure rule."""
from calendar import monthrange
from collections import Counter
from datetime import date, datetime, time, timezone

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy.optimize import minimize_scalar

from .equity_account import ACCOUNT_LIMITATIONS, AccountConfig, simulate_account
from .macro import MacroConfig, _day, _instant, _observations, fred_cutoff, visible_vintage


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


class MacroPolicy(AccountConfig):
    max_release_age: int = Field(100, ge=7, le=366)
    change_threshold: float = Field(0., ge=-1000, le=1000)
    risk_on: float = Field(.8, gt=0, le=.95)
    defensive: float = Field(.4, ge=0, le=.95)
    evaluation_start: str = Field("", description="First decision bar in a fixed monthly-release study")
    evaluation_end: str = Field("", description="Final decision bar, followed by one execution bar")

    @model_validator(mode="after")
    def check_window(self):
        if bool(self.evaluation_start) != bool(self.evaluation_end):
            raise ValueError("Supply both evaluation dates or leave both blank")
        if self.evaluation_start and _day(self.evaluation_start) > _day(self.evaluation_end):
            raise ValueError("The final decision date must be on or after the first")
        if self.defensive > self.risk_on or self.risk_on > self.maximum_gross:
            raise ValueError("Use defensive exposure ≤ risk-on exposure ≤ maximum gross")
        return self


class MacroAllocationConfig(MacroPolicy):
    history_id: str = ""
    macro_result_id: str = ""


def _decision_time(label):
    return datetime.combine(date.fromisoformat(label), time.min, timezone.utc)


def _latest_pair(periods, vintages, cutoff):
    selected = []
    for period in periods:
        if period <= cutoff:
            current = visible_vintage(vintages[period], cutoff)
            if current is not None:
                selected.append((period, current[0], current[2]))
                if len(selected) == 2:
                    break
    return selected


def macro_targets(dates, vintages, capture_at, max_age):
    """A conservative midnight UTC decision uses only completed Chicago vintage days."""
    periods = sorted(vintages,reverse=True)
    output = []
    for label in dates:
        decision = _decision_time(label)
        cutoff = fred_cutoff(decision)
        selected = _latest_pair(periods, vintages, cutoff) if decision <= capture_at else []
        if (len(selected)!=2 or any(v[2] is None for v in selected)
                or (datetime.fromisoformat(cutoff)-datetime.fromisoformat(selected[0][1])).days > max_age):
            output.append(dict(date=label,cutoff=cutoff,change=None))
        else:
            output.append(dict(date=label,cutoff=cutoff,change=selected[0][2]-selected[1][2],
                               latest_period=selected[0][0],latest_vintage=selected[0][1],
                               preceding_period=selected[1][0],preceding_vintage=selected[1][1]))
    return output


def monthly_decision(label, periods, vintages, max_age):
    cutoff = fred_cutoff(_decision_time(label))
    selected = _latest_pair(periods, vintages, cutoff)
    row = dict(date=label, cutoff=cutoff, status="insufficient_history", change=None)
    for name, (period, start, value) in zip(("latest", "preceding"), selected):
        row.update({name+"_period": period, name+"_vintage": start, name+"_value": value})
    if len(selected) < 2:
        return row
    (latest, _, value), (previous, _, prior) = selected
    current, preceding, as_of = map(date.fromisoformat, (latest, previous, cutoff))
    month_end = current.replace(day=monthrange(current.year, current.month)[1])
    if current.day != 1 or preceding.day != 1:
        row["status"] = "requires_month_start_labels"
    elif (current.year-preceding.year)*12 + current.month-preceding.month != 1:
        row["status"] = "missing_calendar_month"
    elif value is None or prior is None:
        row["status"] = "missing_value"
    elif month_end > as_of:
        row["status"] = "incomplete_month"
    else:
        first = next(start for start, _, v in vintages[latest] if start <= cutoff and v is not None)
        row["first_numeric_vintage"] = first
        row["release_age_days"] = (as_of-date.fromisoformat(first)).days
        row["period_age_days"] = (as_of-month_end).days
        if max(row["release_age_days"], row["period_age_days"]) > max_age:
            row["status"] = "stale_observation"
        else:
            row.update(status="eligible", change=value-prior)
    return row


def macro_allocation(config, history, frame, cancel=lambda:False, progress=lambda *_:None, *, archive):
    identity = archive["request"]
    if identity["provider"] != "fred":
        raise ValueError("Choose a saved FRED vintage series for a historical macro rule")
    vintage_config = MacroConfig(provider="fred",series=identity["series"],start=identity["start"],end=identity["end"])
    vintages,_ = _observations(vintage_config,archive)
    return compare_macro_policies(config, history, frame, vintages, _instant(archive["captured_utc"]),
                                  identity["series"], cancel, progress)


def compare_macro_policies(config, history, frame, vintages, capture_at, series_name, cancel, progress):
    assets=history["assets"]
    prices=frame[assets].to_numpy(float)
    dates=frame.date.astype(str).tolist()
    if config.evaluation_start:
        if config.evaluation_start not in dates or config.evaluation_end not in dates[:-1]:
            raise ValueError("Select observed decision dates with one more price bar after the final decision")
        first, last = dates.index(config.evaluation_start), dates.index(config.evaluation_end)
        if _decision_time(dates[last]) > capture_at:
            raise ValueError("The macro archive must cover the final decision timestamp")
        periods = sorted(vintages, reverse=True)
        chosen = []
        for label in dates[first:last+1]:
            if cancel():
                raise InterruptedError()
            chosen.append(monthly_decision(label, periods, vintages, config.max_release_age))
        convention = "fixed-monthly-v1"
    else:
        decisions = macro_targets(dates, vintages, capture_at, config.max_release_age)
        valid = [i for i,row in enumerate(decisions[:-1]) if row["change"] is not None]
        if not valid or valid[-1]-valid[0]+1 < 30 or len(valid)!=valid[-1]-valid[0]+1:
            raise ValueError("Supply at least 30 contiguous decisions with two recent published observations")
        first, last = valid[0], valid[-1]
        chosen = decisions[first:last+1]
        convention = "eligible-interval-v1"
    columns={"constant":np.full(len(chosen),config.risk_on),
             "macro":np.array([config.defensive if r["change"] is not None and r["change"]>config.change_threshold
                               else config.risk_on for r in chosen])}
    wealth=[dict(date=d) for d in dates[first:last+2]]
    results={}
    for name,series in columns.items():
        weights=np.zeros((len(dates),1,len(assets)))
        weights[first:last+1,0,:]=series[:,None]/len(assets)
        account=simulate_account(prices,dates,weights,[name],assets,config,start=first,stop=last+1,cancel=cancel)
        results[name]=dict(metrics=account["metrics"], trades=account["trades"])
        for row,value in zip(wealth,account["equity"]):
            row[name]=value["equity"]
    for row,allocation in zip(chosen,columns["macro"]):
        row["risky_weight"]=float(allocation)
    progress(1,1)
    results["Macro rule"]=dict(decisions=chosen,wealth=wealth)
    if config.evaluation_start:
        counts = Counter(row["status"] for row in chosen)
        results["Sample coverage"] = dict(metrics=dict(decision_bars=len(chosen), eligible_bars=counts["eligible"],
            fallback_bars=len(chosen)-counts["eligible"], first_decision=dates[first], last_decision=dates[last],
            last_execution_bar=dates[last+1]), reasons=[dict(status=k, bars=v) for k,v in sorted(counts.items())])
    detail = ("The sample contains every requested observed decision bar. Missing, stale or nonconsecutive monthly inputs "
              "receive the same exposure as the constant policy. Age is measured from both the end of the observation "
              "month and its first archived numeric vintage." if config.evaluation_start else
              "The legacy interval spans contiguous eligible decisions. Revision age is measured from the visible vintage.")
    return dict(name=("SYNTHETIC · " if history["synthetic"] else "")+"Macro-conditioned exposure",
                synthetic=history["synthetic"],currency=history["currency"],series=series_name,protocol=convention,results=results,
                charts=[dict(section="Macro rule",table="wealth",keys=["constant","macro"],x="date",
                             label="Net wealth · constant and macro-conditioned exposure")],
                limitations=ACCOUNT_LIMITATIONS+[detail, "Macro cutoff uses the last completed Chicago day at 00:00 UTC on the decision date. A change above the threshold triggers defensive exposure. Both policies size at that closing price for the following observed close."])
