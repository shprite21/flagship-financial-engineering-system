import math

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from qresearch.econometrics import VolatilityConfig, _filter, _loss, fit_variance, volatility_study
from qresearch.modeling import ForecastConfig, forecast


def history():
    rng = np.random.default_rng(907)
    prices = 100*np.exp(np.r_[0., np.cumsum(rng.normal(0,.011,240))])
    frame = pd.DataFrame({"date":pd.bdate_range("2001-01-01",periods=len(prices)).strftime("%Y-%m-%d"),"S":prices})
    return {"synthetic":True,"assets":["S"]}, frame


def test_conditional_recursion_and_analytic_gradient():
    y = np.array([.02, .7, 2., .01, .35, 4., 1.1, .5])
    p = np.array([.12, .8])
    scalar = [1.]
    for actual in y:
        scalar.append(1-p.sum()+p[0]*actual+p[1]*scalar[-1])
    assert _filter(y, 1-p.sum(), *p, 1.) == pytest.approx(scalar)
    value, grad = _loss(p, y)
    assert value == pytest.approx(np.mean(np.log(scalar[:-1])+y/scalar[:-1]))
    for i in range(2):
        step = np.zeros(2)
        step[i] = 1e-6
        numerical = (_loss(p+step,y)[0]-_loss(p-step,y)[0])/(2e-6)
        assert grad[i] == pytest.approx(numerical,abs=1e-8)


def test_known_arch_simulation_parameter_recovery_and_units():
    rng = np.random.default_rng(47)
    squared = np.empty(12000)
    h = 1.
    for i in range(len(squared)):
        squared[i] = h*rng.normal()**2
        h = .7+.3*squared[i]
    fit = fit_variance(squared,arch_only=True)
    rescaled = fit_variance(squared*.0001,arch_only=True)
    assert fit["alpha"] == pytest.approx(.3,abs=.04)
    assert fit["omega"] == pytest.approx(.7,abs=.05)
    assert fit["beta"] == 0.
    assert rescaled["omega"] == pytest.approx(fit["omega"]*.0001)
    assert rescaled["alpha"] == pytest.approx(fit["alpha"])
    assert rescaled["formation_qlike"] == pytest.approx(fit["formation_qlike"]+math.log(.0001))


def test_chronology_cusum_and_independent_scores_after_price_perturbation():
    h, frame = history()
    c = VolatilityConfig(formation=120,test_observations=40,refit_every=10)
    orig = volatility_study(c,h,frame)
    section = orig["results"]["Variance forecasts"]
    shocked = frame.copy()
    shocked.loc[shocked.index[-11]:,"S"] *= 2
    alt = volatility_study(c,h,shocked)["results"]["Variance forecasts"]
    assert section["forecasts"][:-11] == alt["forecasts"][:-11]
    assert section["rolling_fits"][:-2] == alt["rolling_fits"][:-2]
    assert section["initial_stationarity"] == alt["initial_stationarity"]
    assert alt["forecasts"][-11]["closing_shift_alarm"]
    for key in ["garch","arch","ewma","constant"]:
        assert section["forecasts"][-11][key] == alt["forecasts"][-11][key]
        scores = [math.log(r[key])+r["squared_log_return"]/r[key] for r in section["forecasts"]]
        assert section["metrics"][key+"_qlike"] == pytest.approx(sum(scores)/len(scores))
    for r in section["forecasts"]:
        assert r["information_through"] < r["date"]
    assert all(r["information_through"] < r["first_forecast"] for r in section["rolling_fits"])
    assert len(section["rolling_fits"]) == 8
    variances = np.diff(np.log(frame.S))**2
    # Reconstruct the initial EWMA backcast and roll through all formation observations.
    initial = variances[-160:-40]
    level = initial.mean()
    for v in initial:
        level = .94*level+.06*v
    assert section["forecasts"][0]["ewma"] == pytest.approx(level)
    assert section["forecasts"][0]["constant"] == pytest.approx(initial.mean())
    assert section["forecasts"][1]["ewma"] == pytest.approx(.94*level+.06*variances[-40])


def test_initial_kpss_statistic_against_explicit_bartlett_sum():
    h, frame = history()
    c = VolatilityConfig(formation=120,test_observations=40)
    report = volatility_study(c,h,frame)
    check = report["results"]["Variance forecasts"]["initial_stationarity"][1]
    series = np.diff(np.log(frame.S))[-160:-40]
    residual = series-series.mean()
    lags = check["kpss_lags"]
    long_run = residual @ residual/len(series)
    for lag in range(1,lags+1):
        long_run += 2*(1-lag/(lags+1))*(residual[:-lag] @ residual[lag:])/len(series)
    statistic = sum(np.cumsum(residual)**2)/(len(series)**2*long_run)
    assert check["kpss_statistic"] == pytest.approx(statistic,rel=1e-9)


def test_paired_hac_loss_interval_against_bartlett_covariance():
    h, frame = history()
    c = VolatilityConfig(formation=100,test_observations=80)
    report = volatility_study(c,h,frame)["results"]["Variance forecasts"]
    diff = np.array([math.log(row["garch"]/row["ewma"])+
                     row["squared_log_return"]*(1/row["garch"]-1/row["ewma"])
                     for row in report["forecasts"]])
    resid = diff-diff.mean()
    long_run_sum = resid@resid + 2*sum((1-lag/6)*(resid[lag:]@resid[:-lag]) for lag in range(1,6))
    margin = 1.95996398454*np.sqrt(long_run_sum)/len(resid)
    assert report["metrics"]["paired_95_lower"] == pytest.approx(diff.mean()-margin, abs=1e-12)
    assert report["metrics"]["paired_95_upper"] == pytest.approx(diff.mean()+margin, abs=1e-12)


def test_volatility_degenerate_window_and_bounded_inputs():
    h, frame = history()
    with pytest.raises(ValueError,match="formation"):
        volatility_study(VolatilityConfig(),h,frame)
    frame["S"] = 100.
    with pytest.raises(ValueError,match="second moment"):
        volatility_study(VolatilityConfig(formation=100,test_observations=20),h,frame)
    with pytest.raises(ValidationError):
        VolatilityConfig(ewma_decay=1)


def test_seasonal_random_walk_matches_independent_lagged_forecast():
    h, frame = history()
    c = ForecastConfig(p=0,d=0,q=0,seasonal_period=5,seasonal_d=1,test_observations=10)
    result = forecast(c,h,frame)["results"]["Forecast validation"]
    for i,row in enumerate(result["forecasts"]):
        expected = frame.S.iloc[-15+i]
        assert row["seasonal_naive"] == expected
        assert row["arima"] == pytest.approx(expected,abs=1e-8)
        assert row["information_through"] < row["date"]
    with pytest.raises(ValidationError):
        ForecastConfig(seasonal_period=5)
    with pytest.raises(ValidationError):
        ForecastConfig(p=3,seasonal_period=2,seasonal_p=1)
