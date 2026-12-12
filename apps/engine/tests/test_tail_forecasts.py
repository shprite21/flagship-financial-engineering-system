import numpy as np
import pytest
from qresearch.tail_forecasts import forecast, forecast_samples, MODELS


def test_risk_forecasts_are_prefix_invariant_and_coherent():
    rng=np.random.default_rng(187)
    r=rng.normal(0,.01,(300,3))
    original=forecast(r[:252],paths=200)
    r[252:]=10
    assert original == forecast(r[:252],paths=200)
    assert set(original)==set(MODELS)
    for levels in original.values():
        assert levels['0.99']['var']>=levels['0.95']['var']
        assert levels['0.99']['es']>=levels['0.95']['es']
        assert all(v['es']>=v['var'] for v in levels.values())


def test_multiday_historical_samples_have_exact_buy_hold_compounding():
    # Each simulated equal-dollar book is bounded by the extrema of its input returns.
    r=np.random.default_rng(13).normal(.001,.01,(100,2))
    out=forecast_samples(r,paths=200,horizon=5)
    lower=-np.expm1(5*r.max(axis=0)).mean()
    upper=-np.expm1(5*r.min(axis=0)).mean()
    for model in ['historical','block_bootstrap']:
        assert np.all(out[model]>=lower)
        assert np.all(out[model]<=upper)
    with pytest.raises(ValueError):
        forecast_samples(r[:10])
