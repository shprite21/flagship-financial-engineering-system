import numpy as np
import pandas as pd
import pytest

from qresearch.portfolio_design import DesignConfig, Group, View, hierarchical_weights, portfolio_design, posterior
from qresearch.service import catalog, check_history_use


def test_design_and_view_direction():
    dates=pd.bdate_range("2019-01-01",periods=151).strftime("%Y-%m-%d")
    assets=list("ABCD")
    frame=pd.DataFrame(100*np.exp(np.random.default_rng(99).normal(0,.012,(151,4)).cumsum(axis=0)),columns=assets)
    frame["date"]=dates
    view=View(exposure={"A":1,"B":-1},annual_excess_return=.04,uncertainty=.01)
    mu=posterior(np.eye(4),np.zeros(4),[view],assets,.05)
    assert 0<mu[0]-mu[1]<.04
    assert hierarchical_weights(np.eye(4))==pytest.approx(np.full(4,.25))
    for mode in ("sample","ewma","ledoit_wolf","one_factor"):
        config=DesignConfig(covariance=mode,group_limits=[Group(assets=["A","B"],gross_cap=.6)],views=[view])
        rows=portfolio_design(config,dict(assets=assets,synthetic=True,currency="USD"),frame)["results"]["Design"]["allocations"]
        assert len(rows)==5
        for row in rows:
            if 'reason' in row:
                assert row['policy']=='maximum_sharpe'
                continue
            weights=row["weights"]
            assert sum(weights.values())==pytest.approx(1,abs=1e-6)
            assert weights["A"]+weights["B"]<=.600001
            assert sum(row["component_volatility"].values())==pytest.approx(row["annual_volatility"])
        if "sample_sharpe" in rows[-1]:
            assert rows[-1]["sample_sharpe"] >= max(r["sample_sharpe"] for r in rows[:-1])-1e-6


def test_registry_and_history_use_guards():
    assert {"history-normalize","portfolio-design","factor-study","option-book","gamma-hedge"} <= catalog().keys()
    data=dict(source=dict(share_execution_eligible=False,share_execution_limits=["index units"]))
    check_history_use("portfolio-design",data)
    with pytest.raises(ValueError,match="index units"):
        check_history_use("factor-study",data)
    data["source"].update(decision_time_eligible=False,decision_time_limits=["revised"])
    with pytest.raises(ValueError,match="revised"):
        check_history_use("var-coverage",data)
