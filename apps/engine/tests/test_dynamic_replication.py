import json
import math
import subprocess
import sys

import numpy as np
import pytest

from evidence.storage import Store
from qresearch.dynamic_replication import DynamicReplicationConfig, _hedge, dynamic_replication, one_period
from qresearch.options import values
from qresearch.service import catalog, run


def test_hand_solved_call_put_and_discounted_parity():
    call = one_period(DynamicReplicationConfig())
    assert call['delta'] == pytest.approx(.5)
    assert call['cash'] == pytest.approx(-40 * math.exp(-.05))
    assert call['price'] == pytest.approx(50 - 40 * math.exp(-.05))
    assert call['up_risk_neutral_weight'] == pytest.approx((math.exp(.05) - .8) / .4)
    put = one_period(DynamicReplicationConfig(option_type='put'))
    assert put['delta'] == pytest.approx(-.5)
    assert put['cash'] == pytest.approx(60 * math.exp(-.05))
    assert call['price'] - put['price'] == pytest.approx(100 - 100 * math.exp(-.05))
    for case in (call, put, one_period(DynamicReplicationConfig(strike=110, rate=-.05))):
        for key in ('down_residual', 'up_residual', 'price_residual'):
            assert case[key] == pytest.approx(0, abs=1e-12)


def test_one_hedge_against_independent_cash_and_liquidation_ledger():
    c = DynamicReplicationConfig(paths=256, hedge_cost_bps=100, option_type='put')
    price = np.insert(np.tile(np.arange(101., 165.), (c.paths, 1)), 0, 100, axis=1)
    price[::2, -1] = 80
    payoff = np.maximum(100 - price[:, -1], 0)
    premium = values(100, 100, 1, .05, .2, 'put')['price']
    delta = values(100, 100, 1, .05, .2, 'put')['delta']
    row, gross, drag = _hedge(c, price, 1, premium, payoff, lambda:False)
    for i in (0, 1):
        opened_cash = premium - delta * 100 - abs(delta) * 100 * .01
        liquidated_cash = delta * price[i, -1] - abs(delta) * price[i, -1] * .01
        expected_net = opened_cash * math.exp(.05) + liquidated_cash - payoff[i]
        assert gross[i] - drag[i] == pytest.approx(expected_net)
        assert drag[i] == pytest.approx(abs(delta) * .01 * (100 * math.exp(.05) + price[i, -1]))
    assert row['error_rmse'] == pytest.approx(np.sqrt(np.mean((gross - drag)**2)))


def test_matched_seed_cadence_cost_and_analytic_benchmark():
    base = DynamicReplicationConfig()
    result = dynamic_replication(base)
    assert result == dynamic_replication(base)
    assert result['synthetic'] and not result['execution_authorized'] and not result['market_validation']
    study = result['results']['Discrete hedge']
    rows = study['cadence']
    assert [row['hedges_before_expiry'] for row in rows] == [1, 4, 16, 64]
    assert rows[-1]['no_cost_rmse'] < rows[0]['no_cost_rmse'] / 3
    assert rows[-1]['mean_drag_at_expiry'] > rows[0]['mean_drag_at_expiry'] > 0
    assert rows[0]['paired_mean_ci95_vs_one'] == [0, 0]
    assert abs(study['metrics']['opening_model_premium'] - study['metrics']['terminal_payoff_pv']) < (
        3 * study['metrics']['terminal_payoff_pv_se']
    )
    free = dynamic_replication(base.model_copy(update={'hedge_cost_bps':0}))['results']['Discrete hedge']
    for charged, uncharged in zip(rows, free['cadence']):
        assert charged['no_cost_rmse'] == uncharged['no_cost_rmse'] == uncharged['error_rmse']
        assert uncharged['mean_drag_at_expiry'] == 0
        assert charged['mean_error'] == pytest.approx(uncharged['mean_error'] - charged['mean_drag_at_expiry'])


def test_zero_realized_vol_and_negative_funding():
    c = DynamicReplicationConfig(realized_volatility=0, rate=-.05, option_type='put')
    metrics = dynamic_replication(c)['results']['Discrete hedge']['metrics']
    assert metrics['analytic_price_at_realized_vol'] == pytest.approx(100 * math.exp(.05) - 100)
    assert metrics['terminal_payoff_pv'] == pytest.approx(metrics['analytic_price_at_realized_vol'])
    assert metrics['terminal_payoff_pv_se'] < 1e-14


def test_validation_and_cancellation():
    for changes in ({'maturity_years':0}, {'paths':16385}, {'paths':True}, {'seed':1.5},
                    {'rate':float('nan')}, {'model_volatility':0}, {'data':'network'}):
        with pytest.raises(ValueError):
            DynamicReplicationConfig(**changes)
    checks = iter([False, False, True])
    with pytest.raises(InterruptedError):
        dynamic_replication(DynamicReplicationConfig(paths=256), cancel=lambda:next(checks))


def test_registered_artifact_exact_replay_in_fresh_process(tmp_path):
    assert catalog()['dynamic-replication-lab']['defaults']['paths'] == 4096
    db = Store(tmp_path/'store')
    c = DynamicReplicationConfig(paths=256, seed=419, option_type='put')
    key = run(db, 'dynamic-replication-lab', c, lambda:False, lambda *_:None)
    record = db.get(key, 'quant_result')
    assert record['inputs'] == {} and record['configuration'] == c.model_dump()
    assert record['code']['source_hashes']['dynamic_replication.py']
    path = tmp_path/'dynamic.json'
    path.write_text(json.dumps(record), encoding='utf-8')
    proc = subprocess.run([sys.executable, '-B', '-m', 'qresearch.replay', str(path)],
                          check=True, capture_output=True, text=True)
    receipt = json.loads(proc.stdout)
    assert receipt['verified'] and receipt['exact']
