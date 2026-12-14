import numpy as np
import pytest
from qresearch.option_simulation import SimulationConfig, hedge_decision, simulate


def test_risk_optimized_adjustment_agrees_with_integer_objective_minimizer():
    cfg=SimulationConfig(hedge_policy='risk_optimized',hedge_threshold_shares=0)
    delta=200.
    trade=hedge_decision(cfg,0,delta,.02,10,100,.1)
    choices=np.arange(-300,301)
    risk=(100*cfg.volatility)**2/(252*cfg.steps_per_day)
    costs=100*(cfg.hedge_cost_bps+cfg.hedge_slippage_bps)/10000
    loss=cfg.hedge_risk_aversion*risk*(delta+choices)**2+costs*np.abs(choices)
    assert abs(trade-choices[np.argmin(loss)])<=1
    assert hedge_decision(cfg,0,0,.02,10,100,.1) is None


def test_cost_monotonicity_and_no_hedge_control():
    low=SimulationConfig(hedge_policy='risk_optimized',hedge_threshold_shares=0)
    high=low.model_copy(update={'hedge_cost_bps':10})
    a=hedge_decision(low,0,200,.02,10,100,.1)
    b=hedge_decision(high,0,200,.02,10,100,.1)
    assert abs(b or 0)<=abs(a or 0)
    cfg=SimulationConfig(hedge_policy='none',steps=80)
    result=simulate(cfg)['results']['Options simulation']
    assert not any(t['asset']=='stock' for t in result['trades'])
    assert result['metrics']['liquidation_adjusted_pnl']<=result['metrics']['net_pnl']


def test_future_spot_changes_do_not_change_prior_hedging_orders():
    cfg=SimulationConfig(hedge_policy='adaptive',steps=80)
    spots=100*np.exp(np.r_[0,np.cumsum(np.random.default_rng(8).normal(0,.001,80))])
    a=simulate(cfg,spots=spots)['results']['Options simulation']
    spots[50:]*=1.1
    b=simulate(cfg,spots=spots)['results']['Options simulation']
    assert a['equity'][:50]==b['equity'][:50]
    assert all(t['signal_step']<t['step'] for t in a['trades'])


def test_latency_uses_frozen_targets():
    cfg = SimulationConfig(steps=80)
    result = simulate(cfg, hedge_delay=3, adverse_strength=1.)['results']['Options simulation']
    stock = [t for t in result['trades'] if t['asset']=='stock']
    assert stock
    for trade in stock:
        step = trade['step']
        assert trade['signal_step']==step-3
        assert result['equity'][step-3]['hedge_target']==result['equity'][step-1]['shares']+trade['quantity']
    with pytest.raises(ValueError):
        simulate(cfg, hedge_delay=0)
