import numpy as np
import pandas as pd
from qresearch.spread_discovery import discover, causal_hedges, pca_residuals, execution_eligibility, ou_diagnostics


def test_discovery_ignores_future_and_does_not_invent_borrow():
    rng=np.random.default_rng(42)
    walk=np.cumsum(rng.normal(0,.01,400))
    error=np.zeros(400)
    for i in range(1,400): error[i]=.9*error[i-1]+rng.normal(0,.002)
    frame=pd.DataFrame({'A':100*np.exp(walk+error),'B':100*np.exp(walk)},index=pd.bdate_range('2020-01-01',periods=400).strftime('%Y-%m-%d'))
    date=frame.index[299]
    before=discover(frame,date,groups={'same_business':['A','B']})
    frame.iloc[300:]*=3
    assert before==discover(frame,date,groups={'same_business':['A','B']})
    assert before[0]['fit']['eligible']
    assert not before[0]['executable_eligible']
    assert not execution_eligibility(['A'],date,[dict(asset='A',available_at='2099-01-01',effective_from='1900-01-01')])['eligible']


def test_dynamic_hedges_do_not_use_response_at_decision_to_fit_same_residual():
    x=np.cumsum(np.random.default_rng(11).normal(size=(200,2)),axis=0)
    for method in ['rolling','kalman']:
        a=causal_hedges(x,window=40,method=method)
        changed=x.copy(); changed[100:,0]+=500
        b=causal_hedges(changed,window=40,method=method)
        assert a[:60]==b[:60]
        assert a[60]['hedge_ratio']==b[60]['hedge_ratio']


def test_pca_residual_orthogonal_to_frozen_loadings():
    rng=np.random.default_rng(66)
    train=rng.normal(size=(200,4)); evaluation=rng.normal(size=(20,4))
    residual,fit=pca_residuals(train,evaluation,2)
    np.testing.assert_allclose((residual/fit['scale'])@np.array(fit['loadings']),0,atol=1e-14)


def test_explosive_spread_has_no_ou_half_life():
    x=1.01**np.arange(100)
    assert ou_diagnostics(x)['half_life'] is None


def test_cost_borrow_and_adv_limits_use_only_known_records():
    records=[dict(asset='A',available_at='2020-01-01',effective_from='2020-01-01',
                  dollar_adv=100000,borrow_available=True,one_way_cost_bps=5,annual_borrow_rate=.03)]
    reasons=execution_eligibility(['A'],'2020-01-02',records,notional={'A':-1001},
                                  max_cost_bps=4,max_borrow=.02)['reasons']
    assert len(reasons)==3
    assert execution_eligibility(['A'],'2020-01-02',records,notional={'A':-1000},
                                  max_cost_bps=5,max_borrow=.03)['eligible']
