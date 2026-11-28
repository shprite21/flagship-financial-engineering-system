from datetime import date, timedelta
from math import sqrt

import numpy as np
import pytest

from personal_portfolio.risk import allocation_history, analyze_risk


def panel(returns, assets):
    prices = np.vstack([np.ones(len(assets)), np.cumprod(1+np.array(returns), axis=0)])*100
    days = [(date(2020,1,1)+timedelta(days=i)).isoformat() for i in range(len(prices))]
    return days, {d: dict(zip(assets,p)) for d,p in zip(days,prices)}


def holding(name, value, wrapper="stock", units=None):
    return dict(instrument=name, value=value, wrapper=wrapper, units=units)


def test_signed_euler_risk_contribution_shrunk_covariance_and_rolls():
    r = np.array([.01,-.01]*30)
    days, marks = panel(np.column_stack([r, -r]), ["A","B"])
    result = analyze_risk(days[-1],[holding("A",800),holding("B",200)],marks,1000, options={"shrinkage":.2})
    risk = result["risk"]
    vol = r.std(ddof=1)*sqrt(252)
    for estimator in ("sample", "shrinkage_model"):
        model = risk[estimator]
        assert sum(c["component"] for c in model["contributions"].values()) == pytest.approx(model["volatility"])
        assert sum(model["group_components"]["asset_class"].values()) == pytest.approx(model["volatility"])
    assert risk["sample"]["volatility"] == pytest.approx(.6*vol)
    assert risk["sample"]["contributions"]["B"]["share"] == pytest.approx(-1/3)
    assert risk["shrinkage_model"]["annual_covariance"][0][1] == pytest.approx(-.8*vol**2)
    assert risk["sample"]["correlation"][0][1] == pytest.approx(-1)
    assert len(risk["current_basket"]["rolling_21"]) == 40
    assert all(row["status"] == "unavailable" for row in risk["current_basket"]["tails"])


def test_missing_zero_and_sparse_inputs_do_not_become_total_nav_risk():
    days, marks = panel([[.01]]*30, ["A"])
    marks[days[12]] = {}
    marks[days[-1]]["B"] = 20
    result = analyze_risk(days[-1],[holding("A",600),holding("B",200)],marks,1000)
    risk = result["risk"]
    assert risk["excluded_weight"] == pytest.approx(.2)
    assert risk["observations"] == 28
    assert risk["sample"]["contributions"]["A"]["weight"] == pytest.approx(.6)
    assert result["construction"]["status"] == "unavailable"
    assert analyze_risk(days[-1], [holding("A",None)],marks,1000)["risk"]["status"] == "unavailable"
    assert analyze_risk(days[-1], [],{},0)["allocation"]["status"] == "unavailable"
    flat = analyze_risk(days[-1], [holding("A",100)],{d:{"A":100} for d in days},100)
    assert flat["risk"]["sample"]["contributions"]["A"]["share"] is None
    assert flat["risk"]["sample"]["correlation"] == [[None]]
    assert flat["construction"]["alternatives"]["Maximum Sharpe"]["status"] == "unavailable"


def test_tail_sample_thresholds_and_real_inr_losses_vs_frozen_basket():
    sequence = np.tile([-.03,-.02,-.01,.01,.02,.03],100)
    days, marks = panel(sequence[:,None], ["A"])
    returns = dict(zip(days[1:],sequence))
    pnl = {d: 10*r for d,r in returns.items()}
    result = analyze_risk(days[-1],[holding("A",1000)],marks,2000,actual_returns=returns,options={"actual_pnl":pnl})
    for row in result["actual"]["tails"]:
        assert row["es_pct"] == pytest.approx(.03)
        assert row["es_inr"] == pytest.approx(.3)
    for row in result["risk"]["current_basket"]["tails"]:
        assert row["var_pct"] == pytest.approx(.015)
        assert row["es_inr"] == pytest.approx(30)
    result = analyze_risk(days[399],[],{},None,actual_returns=returns)
    assert result["actual"]["tails"][0]["status"] == "available"
    assert result["actual"]["tails"][0]["var_inr"] is None
    assert result["actual"]["tails"][1]["status"] == "unavailable"


def test_effective_disclosure_revisions_and_nested_lookthrough_overlap():
    positions = [holding("DIRECT",200),holding("ETF",300,"etf"),holding("FUND",200,"mutual fund")]
    classes = [{"instrument":name,"date":"2020-01-01","asset_class":"Equity","sector":"Tech","market_cap":"Large"}
               for name in ["DIRECT","OTHER"]]
    books = [
        dict(instrument="ETF",date="2020-01-10",published="2020-01-20",underlying="DIRECT",weight=.5),
        dict(instrument="ETF",date="2020-02-01",published="2020-05-05",underlying="OTHER",weight=1),
        dict(instrument="FUND",date="2020-01-20",published="2020-01-25",underlying="ETF",weight=.5)]
    rows = allocation_history([dict(date=d,nav=1000,positions=positions) for d in ["2020-01-19","2020-03-01","2020-06-01"]],classes,books)
    assert not rows[0]["overlap"]
    assert rows[1]["overlap"][0]["via"] == pytest.approx({"DIRECT":.2,"ETF":.15,"FUND":.05})
    assert rows[1]["fund_lookthrough_coverage"] == pytest.approx(.4)
    assert rows[1]["unclassified_weight"] == pytest.approx(.3)
    assert rows[1]["concentration"]["hhi"] == pytest.approx(.4**2)
    assert rows[2]["overlap"][0]["underlying"] == "OTHER"
    shocks = [dict(kind="sector",target="Tech",change=-.1)]
    result = analyze_risk("2020-03-01", positions, {}, 1000, classifications=classes,disclosures=books,options={"shocks":shocks})
    assert result["stress"]["price_shocks"][0]["pnl_inr"] == pytest.approx(-40)


def test_optimizer_group_constraints_gmv_and_infeasibility():
    # Exact orthogonal return sequences give sample variances in a 1:4 ratio.
    r = np.tile([[.01,.02],[.01,-.02],[-.01,.02],[-.01,-.02]],(10,1))
    days, marks = panel(r, ["A","B"])
    positions = [holding("A",100),holding("B",200)]
    classes = [dict(instrument=k,date=days[0],sector=group) for k,group in [("A","Tech"),("B","Bank")]]
    def alternatives(**opts):
        return analyze_risk(days[-1],positions,marks,300,classifications=classes,options=opts)["construction"]["alternatives"]
    rows = alternatives()
    assert rows["Global minimum variance"]["weights"] == pytest.approx({"A":.8,"B":.2}, abs=1e-5)
    assert rows["Risk parity"]["weights"] == pytest.approx({"A":2/3,"B":1/3}, abs=1e-5)
    assert rows["Volatility targeting"]["annual_volatility"] <= .120001
    assert all(row["status"] == "unavailable" for n,row in alternatives(max_weight=.4).items() if n != "Current allocation")
    constrained = alternatives(group_limits=[dict(dimension="sector",label="Tech",maximum=.55)])
    assert constrained["Global minimum variance"]["weights"]["A"] == pytest.approx(.55,abs=1e-6)
    assert constrained["Risk parity"]["max_risk_budget_deviation"] > 0


def test_execution_freezes_units_costs_cash_and_next_eligible_session():
    r = np.tile([[.001,-.002],[-.001,.003]], (20,1))
    days, marks = panel(r, ["stock","fund"])
    pos = [holding("stock",720,"stock",6),holding("fund",17.7,"mutual fund",1.77)]
    next_day = (date.fromisoformat(days[-1])+timedelta(days=3)).isoformat()
    execution = dict(sessions=[days[-1],next_day], settled_cash=87.35, decision_prices={"stock":120, "fund":10},
                     execution_prices={next_day:{"stock":89,"fund":11}})
    opts = {"fee_bps":100,"execution":execution}
    rows = analyze_risk(days[-1],pos,marks,1000,options=opts)["construction"]["alternatives"]
    trade = rows["Equal weight"]["rebalance"]
    assert trade["execution_date"] == next_day
    sell, buy = trade["fills"]
    assert sell["requested"] == "-2" and sell["filled"] == "-2"
    assert float(buy["requested"]) == pytest.approx(48.23)
    assert float(buy["filled"]) == pytest.approx(7.862)
    assert float(trade["unsettled_sale_proceeds"]) == pytest.approx(2*89*.99)
    assert float(trade["residual_settled_cash"]) == pytest.approx(87.35 - 7.862*11*1.01)
    assert float(trade["costs_inr"]) == pytest.approx(.01*(2*89 + 7.862*11))


def test_factor_beta_intervals_regimes_and_future_information_cutoff():
    market = np.random.default_rng(42).normal(0,.01,200)
    days, marks = panel(market[:, None], ["A"])
    factors = {d:dict(market=r) for d,r in zip(days[1:],market)}
    actual = {d:.0005+1.5*r for d,r in zip(days[1:],market)}
    def run():
        return analyze_risk(days[125],[holding("A",100)],marks,100,actual_returns=actual,factors=factors)
    result = run()
    assert result["factors"]["coefficients"]["market"]["estimate"] == pytest.approx(1.5)
    assert result["factors"]["beta"] == pytest.approx(1.5)
    assert len(result["regimes"]["rows"]) == 42
    assert result["regimes"]["rows"][0]["date"] == days[84]
    for d in days[126:]:
        marks[d]["A"] = 12
        factors[d]["market"] = .5
        actual[d] = .8
    assert run() == result
