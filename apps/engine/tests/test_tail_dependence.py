import numpy as np
import pandas as pd
import pytest
from scipy.special import ndtr, stdtr

from evidence.storage import Store, canonical
from qresearch.history import ScenarioConfig
from qresearch.replay import replay
from qresearch.service import check_history_use, run
from qresearch.tail_dependence import TailConfig, _crises, _empirical_inverse, _joint_tails, _latent_correlation, tail_study


def setup_panel():
    rng = np.random.default_rng(123)
    logs = rng.normal(0,.01,(400,3))
    frame = pd.DataFrame(100*np.exp(logs.cumsum(axis=0)),columns=["A","B","C"])
    frame.insert(0,"date",pd.bdate_range("2019-01-02",periods=len(logs)).strftime("%Y-%m-%d"))
    return {"assets":["A","B","C"],"synthetic":False},frame


def test_empirical_inverse_exact_support_and_heavy_tail_dependence():
    ordered = np.array([[-2.,1.],[0.,3.],[7.,6.]])
    u = np.array([[0.,1.],[.34,.67],[.999,.001]])
    assert np.array_equal(_empirical_inverse(u,ordered),[[-2,6],[0,6],[7,1]])
    rng=np.random.default_rng(451)
    z=rng.normal(size=(100000,2))
    g=ndtr(z)
    t=stdtr(4,z/np.sqrt(rng.chisquare(4,len(z))/4)[:,None])
    for uniforms in (g,t):
        assert (uniforms<.05).mean(axis=0) == pytest.approx([.05,.05],abs=.004)
    assert np.mean((t<.05).all(axis=1)) > 2*np.mean((g<.05).all(axis=1))
    assert np.array_equal(_latent_correlation(np.ones((10,2))),np.eye(2))


def test_asof_causality_and_liquidation_cashflow_identity():
    history,frame = setup_panel()
    c = TailConfig(as_of=frame.date.iloc[299],formation=150,paths=5000,correlation_blend=0.)
    out = tail_study(c,history,frame)
    frame.loc[300:,"A"] *= 13
    assert tail_study(c,history,frame) == out
    section = out["results"]["Tail dependence"]
    for name in ["Student-t","Gaussian"]:
        rows = {r["scenario"]:r for r in section["simulations"] if r["copula"]==name}
        for metric in ["mean_loss","var_loss","expected_shortfall"]:
            before = rows["Baseline"][metric]
            assert rows["Liquidation"][metric] == pytest.approx(before+(1-before)*c.liquidation_bps/10000)
            assert rows["Correlation"][metric] == pytest.approx(before)
        assert rows["Baseline"]["expected_shortfall"] >= rows["Baseline"]["var_loss"]
    with pytest.raises(ValueError,match="observed close"):
        tail_study(c.model_copy(update={"as_of":"2045-01-01"}),history,frame)
    with pytest.raises(ValueError,match="decision time"):
        check_history_use("tail-dependence",{"source":{"decision_time_eligible":False,"decision_time_limits":["late FX fixing"]}})


def test_lagged_exceedances_use_prior_thresholds_and_aligned_denominators():
    rng = np.random.default_rng(21)
    x = rng.normal(size=180)
    returns = np.stack([x,np.r_[0.,x[:-1]]],axis=1)
    c = TailConfig(formation=100,tail_window=30)
    row = _joint_tails(returns,["lead","lag"],c)[0]
    events=[]
    for i in range(80,180):
        h = sorted(x[i-30:i])
        cutoff = .1*h[2]+.9*h[3]  # 10th percentile at ordered index 2.9.
        events.append(x[i]<cutoff)
    assert row["conditioning_hits"] == sum(events)
    assert row["eligible_lagged_hits"] == sum(events[:-1])
    assert row["next_session_rate"] == 1.


def test_historical_stress_is_buy_and_hold_and_synthetic_is_unavailable():
    dates = ["2020-02-19","2020-02-20","2020-03-23"]
    px = np.array([[100.,10.],[200.,5.],[50.,5.]])
    rows = _crises(px,dates,False)
    assert rows[0]["status"].startswith("Both")
    assert rows[1]["portfolio_return"] == pytest.approx(-.5)
    assert rows[1]["max_drawdown"] == pytest.approx(-.6)
    assert rows[1]["worst_observed_return"] == pytest.approx(-.6)
    assert all("portfolio_return" not in row for row in _crises(px,dates,True))


def test_tail_action_freezes_and_replays(tmp_path):
    db = Store(tmp_path/"registry")
    history = run(db,"history-scenario",ScenarioConfig(observations=160,assets=3),lambda:False,lambda *_:None)
    key = run(db,"tail-dependence",TailConfig(history_id=history,formation=100,paths=5000),lambda:False,lambda *_:None)
    record = db.get(key,"quant_result")
    path = tmp_path/"tail.json"
    path.write_text(canonical(record),encoding="utf-8")
    assert replay(path)["exact"]
