import numpy as np
import pytest
from qresearch.risk_diagnostics import gaussian_components,evt_tail


def test_component_risk_adds_up_and_marginals_match_finite_differences():
    r=np.random.default_rng(73).normal(0,[.01,.02,.03],(400,3));w=np.array([.2,.3,.5])
    base=gaussian_components(r,w)
    assert sum(base['component_es'])==pytest.approx(base['es'])
    assert sum(base['component_var'])==pytest.approx(base['var'])
    for j in range(3):
        bump=np.eye(3)[j]*1e-5
        plus=gaussian_components(r,w+bump);minus=gaussian_components(r,w-bump)
        assert (plus['es']-minus['es'])/2e-5==pytest.approx(base['marginal_es'][j],rel=1e-7)


def test_evt_requires_sufficient_tail_and_handles_exponential_reference():
    x=np.random.default_rng(91).exponential(size=10000)
    assert not evt_tail(x[:252])['available']
    result=evt_tail(x)
    assert result['available'] and result['es']>=result['var']
    assert result['var']==pytest.approx(-np.log(.01),rel=.12)
    assert result['es']==pytest.approx(1-np.log(.01),rel=.12)
    at_threshold=evt_tail(x,confidence=.95)
    assert at_threshold['available']
    assert at_threshold['var']==pytest.approx(at_threshold['threshold'])
