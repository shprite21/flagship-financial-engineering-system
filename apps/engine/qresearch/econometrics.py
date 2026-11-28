"""Walk-forward variance forecasts and a sequential variance-shift diagnostic."""
from __future__ import annotations

from inspect import signature
from math import log
import warnings

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.optimize import minimize
from scipy.signal import lfilter
from statsmodels.regression.linear_model import OLS
from statsmodels.tsa.stattools import kpss

from .modeling import stationarity


class VolatilityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_default=True)
    history_id: str = ""
    asset: str = ""
    formation: int = Field(252, ge=80, le=1000)
    test_observations: int = Field(126, ge=10, le=1260)
    refit_every: int = Field(21, ge=5, le=252)
    ewma_decay: float = Field(.94, gt=0, lt=1)
    shift_variance_ratio: float = Field(2., gt=1, le=10)
    shift_threshold: float = Field(8., gt=0, le=50)


def _filter(y, omega, alpha, beta, initial):
    """h[0] is the backcast, h[t+1] uses y[t] and h[t]."""
    later, _ = lfilter([1.], [1., -beta], omega+alpha*y, zi=[beta*initial])
    return np.concatenate(([initial], later))


def _loss(params, y):
    alpha, beta = params
    h = _filter(y, 1-alpha-beta, alpha, beta, 1.)[:-1]
    if np.any(h <= 0):
        return 1e12, np.zeros(2)
    # Exact gradient of the conditional Gaussian objective. Variance targeting
    # makes the intercept derivative -1 for each normalized parameter.
    da = _filter(y, -1., 1., beta, 0.)[:-1]
    db = _filter(h, -1., 1., beta, 0.)[:-1]
    common = (1-y/h)/h
    return float(np.mean(np.log(h)+y/h)), np.array([np.mean(common*da), np.mean(common*db)])


def fit_variance(squared, *, arch_only=False):
    target = float(np.mean(squared))
    if not np.isfinite(target) or target < 1e-18:
        raise ValueError("Formation returns need a measurable nonzero second moment")
    y = squared/target
    best = None
    starts = [(.12, 0.)] if arch_only else [(.08,.86), (.18,.35)]
    for start in starts:
        opt = minimize(_loss, start, args=(y,), jac=True, method="SLSQP",
                       bounds=[(0.,.995), (0.,0. if arch_only else .995)],
                       constraints=[dict(type="ineq", fun=lambda p: .995-p.sum(),
                                         jac=lambda _: np.array([-1.,-1.]))],
                       options=dict(maxiter=150, ftol=1e-10))
        if opt.success and np.isfinite(opt.fun) and opt.x.sum() <= .99500001:
            if best is None or opt.fun < best.fun:
                best = opt
    if best is None:
        raise ValueError("Conditional variance optimization failed to converge inside the stationary domain")
    alpha, beta = map(float, best.x)
    omega = target*(1-alpha-beta)
    return dict(omega=omega, alpha=alpha, beta=beta, target=target,
                next_variance=float(_filter(squared,omega,alpha,beta,target)[-1]),
                formation_qlike=float(log(target)+best.fun))


def _stationarity(series, label):
    adf = stationarity(series)
    out = dict(series=label, adf_statistic=adf["adf_statistic"], adf_p=adf["p_value"],
               kpss_statistic=None, kpss_p=None, kpss_lags=None, warnings=[])
    if adf["adf_statistic"] is None:
        out["warnings"] = [adf["status"]]
        return out
    compat = {"result_object": False} if "result_object" in signature(kpss).parameters else {}
    with warnings.catch_warnings(record=True) as notes:
        warnings.simplefilter("always")
        stat, p, lags, _ = kpss(series, regression="c", nlags="auto", **compat)
    out.update(kpss_statistic=float(stat), kpss_p=float(p), kpss_lags=int(lags),
               warnings=[str(n.message).strip() for n in notes])
    return out


def volatility_study(config, history, frame, cancel=lambda: False, progress=lambda *_: None):
    asset = config.asset or history["assets"][0]
    if asset not in history["assets"]:
        raise ValueError("Choose an asset in the frozen history")
    prices = frame[asset].to_numpy(float)
    dates = frame.date.astype(str).tolist()
    if len(prices) <= config.formation+config.test_observations:
        raise ValueError("Supply at least formation + test observations + one initial close")
    if not np.isfinite(prices).all() or (prices <= 0).any():
        raise ValueError("Volatility scoring requires finite positive prices")
    logs = np.log(prices)
    squared = np.diff(logs)**2
    start = len(squared)-config.test_observations
    initial_logs = logs[start-config.formation:start+1]
    diagnostic = [_stationarity(initial_logs,"log price"), _stationarity(np.diff(initial_logs),"log return")]
    initial_variance = float(squared[start-config.formation:start].mean())
    rows, fits = [], []
    model_names = ("constant", "ewma", "arch", "garch")
    scores = {name: [] for name in model_names}
    shift_score = 0.
    for i in range(start, len(squared)):
        if cancel():
            raise InterruptedError()
        if (i-start) % config.refit_every == 0:
            train = squared[i-config.formation:i]
            models = {name: fit_variance(train, arch_only=name=="arch") for name in ("arch","garch")}
            const = models["garch"]["target"]
            variances = {"constant":const,
                         "ewma":float(_filter(train,0.,1-config.ewma_decay,config.ewma_decay,const)[-1]),
                         **{name: fit["next_variance"] for name, fit in models.items()}}
            for name, fit in models.items():
                fits.append(dict(model=name, window_first_return=dates[i-config.formation+1],
                                 information_through=dates[i], first_forecast=dates[i+1], **fit))
        actual = float(squared[i])
        row = dict(date=dates[i+1], information_through=dates[i], squared_log_return=actual)
        for name, variance in variances.items():
            if not np.isfinite(variance) or variance <= 0:
                raise ValueError("Conditional variance is outside the numerical domain")
            row[name] = variance
            scores[name].append(log(variance)+actual/variance)
        # This likelihood-ratio diagnostic first becomes available at date[i+1].
        ratio = config.shift_variance_ratio
        shift_score = max(0., shift_score+.5*((1-1/ratio)*actual/initial_variance-log(ratio)))
        row.update(closing_shift_score=shift_score, closing_shift_alarm=shift_score>=config.shift_threshold)
        if row["closing_shift_alarm"]:
            shift_score = 0.
        rows.append(row)
        # Update state only after recording the shared target and every forecast.
        variances["ewma"] = config.ewma_decay*variances["ewma"]+(1-config.ewma_decay)*actual
        for name, fit in models.items():
            variances[name] = fit["omega"]+fit["alpha"]*actual+fit["beta"]*variances[name]
        progress(i-start+1, config.test_observations)
    metrics = {name+"_qlike": float(np.mean(values)) for name, values in scores.items()}
    metrics["garch_minus_ewma_qlike"] = metrics["garch_qlike"]-metrics["ewma_qlike"]
    delta = np.subtract(scores["garch"], scores["ewma"])
    lower = upper = None
    if len(delta) >= 60 and np.ptp(delta) > 1e-12:
        paired = OLS(delta,np.ones((len(delta),1))).fit(cov_type="HAC", cov_kwds={"maxlags":5}, use_t=False)
        lower, upper = map(float, paired.conf_int(alpha=.05)[0])
    metrics.update(paired_95_lower=lower, paired_95_upper=upper)
    metrics["evaluation_observations"] = len(rows)
    metrics["shift_alarms"] = sum(r["closing_shift_alarm"] for r in rows)
    section = "Variance forecasts"
    return dict(name=("SYNTHETIC · " if history["synthetic"] else "")+asset+" · variance forecast comparison",
                history_id=config.history_id, synthetic=history["synthetic"],
                calibration=dict(asset=asset, initial_first_close=dates[start-config.formation], initial_last_close=dates[start],
                                 initial_second_moment=initial_variance, first_forecast=dates[start+1], last_forecast=dates[-1]),
                results={section:dict(metrics=metrics, forecasts=rows, rolling_fits=fits, initial_stationarity=diagnostic)},
                charts=[dict(section=section,table="forecasts",keys=list(model_names),x="date",label="One-step conditional variance"),
                        dict(section=section,table="forecasts",keys=["closing_shift_score"],x="date",label="Closing variance-shift CUSUM")],
                limitations=["Squared daily log returns proxy latent variance under a zero conditional mean. QLIKE is log variance plus squared return divided by variance. Lower scores are better on a common series and scale.",
                             "Refits restart the EWMA and GARCH filters on the same trailing window. Constant variance stays fixed between refits. Diagnostic p-values use the initial formation window. KPSS boundary p-values carry interpolation warnings.",
                             "The closing CUSUM compares a fixed initial variance with a specified upward shift. Clustering can trigger alarms. Thresholds are descriptive and each alarm resets the score."])
