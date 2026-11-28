import numpy as np
import pandas as pd
import pytest

from qresearch.factor_study import FactorConfig, factor_study, features, published_ranks, selection
from qresearch.option_book import BookConfig, HedgeConfig, Quote, hedge_study, option_book, put_marks
from qresearch.option_methods import MethodsConfig, lattice
from qresearch.options import values


def test_factor_dates_purge_and_future_perturbation():
    rng=np.random.default_rng(12)
    panel=pd.DataFrame(100*np.exp(rng.normal(0,.01,(220,5)).cumsum(axis=0)),columns=list("ABCDE"))
    panel["date"]=pd.bdate_range("2018-01-01",periods=220).strftime("%Y-%m-%d")
    h=dict(assets=list("ABCDE"),synthetic=True,currency="USD")
    c=FactorConfig(train_sessions=60,embargo=5,refit_every=10)
    run=factor_study(c,h,panel)["results"]["Factor evaluation"]
    for fit in run["coefficients"]:
        last=panel.index[panel.date==fit["last_training_outcome"]].item()
        assert panel.date.iloc[last+5] == fit["decision"]
    base=panel.date.iloc[192]
    panel.loc[192:,"A"]*=1.5
    changed=factor_study(c,h,panel)["results"]["Factor evaluation"]
    for key,day in [("observations","outcome"),("wealth","date"),("coefficients","decision")]:
        assert [v for v in run[key] if v[day]<base] == [v for v in changed[key] if v[day]<base]
    assert np.all(features(np.ones((70,5)))==0)
    assert selection(np.ones(5)) == pytest.approx(np.full(5,.2))


def test_quote_inversion_dates_and_signed_greeks():
    q=Quote(expiry="2026-01-02",strike=100,side="put",bid=0,ask=1,contracts=-3)
    expected=values(100,100,1,.03,.2,"put")
    price=expected["price"]
    q=q.model_copy(update={"bid":price-.01,"ask":price+.01})
    book=option_book(BookConfig(quotes=[q]))["results"]["Book"]
    node=book["quote_nodes"][0]
    assert node["bid_iv"] < .2 < node["ask_iv"]
    assert node["mid_iv"] == pytest.approx(.2,abs=1e-9)
    assert book["metrics"]["delta"] == pytest.approx(-300*expected["delta"])
    bad=option_book(BookConfig(quotes=[q.model_copy(update={"bid":105,"ask":106})]))["results"]["Book"]
    assert bad["quote_nodes"][0]["mid_iv"] is None and bad["metrics"]["gamma"] is None
    p,d,g=put_marks(np.array([100.]),100,1,.2)
    zero_rate=values(100,100,1,0,.2,"put")
    assert [p.item(),d.item(),g.item()]==pytest.approx([zero_rate[k] for k in ("price","delta","gamma")])


def test_publication_cutoff_late_revision_and_staleness():
    rows = ("asset,factor,period_end,published_utc_date,value\n"
            "A,value,2019-12-01,2019-12-02,1\n"
            "B,value,2019-12-01,2019-12-03,2\n"
            "A,value,2019-12-01,2020-01-03,4\n"
            "A,value,2019-10-01,2020-01-04,0\n")
    dates = [f"2020-01-{day:02}" for day in range(2,7)]
    names, values = published_ranks(rows,["A","B"],dates,0,100)
    assert names == ("value",)
    assert values[:4,0,0].tolist() == [-1.,-1.,1.,1.]
    with pytest.raises(ValueError,match="recent published"):
        published_ranks(rows,["A","B"],dates,0,5)


def test_paired_endowment_cash_settlement_and_costs():
    c=HedgeConfig(paths=64,sessions=10,seed=27)
    result=hedge_study(c)["results"]
    paths=result["Paired comparison"]["path_pnl"]
    s=c.volatility/np.sqrt(252)
    z=np.random.default_rng(c.seed).standard_normal((c.paths,c.sessions))
    terminal=100*np.exp((s*z-.5*s*s).sum(axis=1))
    fair=values(100,100,c.sessions/252,0,c.volatility,"put")["price"]
    expected=1000*(fair-np.maximum(100-terminal,0))
    assert [p["unhedged"] for p in paths]==pytest.approx(expected,abs=1e-8)
    assert result["delta_gamma"]["metrics"]["gamma_rmse"] < result["delta"]["metrics"]["gamma_rmse"]
    assert result["unhedged"]["metrics"]["mean_cost"]==0
    assert result["delta"]["metrics"]["mean_cost"]>0


def test_american_put_published_reference():
    # Short-maturity put from Ju's table as reproduced in QuantLib's American-option suite.
    cfg=MethodsConfig(spot=40,strike=40,maturity_years=.3333,rate=.0488,volatility=.2,option_type="put")
    assert lattice(cfg,512,True)[1]==pytest.approx(1.576,abs=.005)
