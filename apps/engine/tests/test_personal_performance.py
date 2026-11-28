from datetime import date, timedelta
from math import prod

import pytest

from personal_portfolio.account import history
from personal_portfolio.performance import analyze_performance, xirr


def event(kind, day, **fields):
    return dict(account="fixture",kind=kind,date=day,**fields)


def benchmark(day, level=100):
    return event("benchmark",day,instrument="NIFTY 50 TRI",price=level,convention="TRI")


def perf(records, end):
    return analyze_performance(history(records,end),records)


def test_flat_market_cashflow_identity_and_flow_adjusted_drawdown():
    a,b = "2026-04-06","2026-04-07"
    records = [event("deposit",a,amount=10000),event("buy",a,instrument="A",quantity=40,price=100,fees=10),
               event("mark",a,instrument="A",price=100),benchmark(a),event("deposit",b,amount=5000),
               event("mark",b,instrument="A",price=100),benchmark(b)]
    ledger = history(records,b)
    result = analyze_performance(ledger,records)
    assert ledger[a]["cash"] == 5990
    assert [r["portfolio_wealth"] for r in result["series"]] == [9990,14990]
    assert [r["benchmark_wealth"] for r in result["series"]] == [10000,15000]
    assert result["metrics"]["investment_pnl"] == -10
    assert result["metrics"]["twr"] == pytest.approx(-.001)
    assert result["metrics"]["max_drawdown"] == pytest.approx(-.001)
    assert result["series"][-1]["portfolio_index"] == pytest.approx(99.9)


def test_xirr_root_count_and_numerical_boundaries():
    a,b,c = "2021-01-01","2022-01-01","2023-01-01"
    assert xirr([(a,-100),(b,110)])[0] == pytest.approx(.1)
    assert xirr([(a,-120),(a,20),(b,100)])[0] == pytest.approx(0,abs=1e-12)
    assert "2 distinct" in xirr([(a,-100),(b,230),(c,-132)])[1]
    assert "0 distinct" in xirr([(a,-100),(b,10),(c,-100)])[1]
    assert xirr([(a,-100),(b,220),(c,-121)])[0] == pytest.approx(.1)
    assert xirr([(a,100),(b,2)])[0] is None
    assert xirr([(a,-1),(b,1e8)])[0] == pytest.approx(1e8-1)


def test_holiday_cash_and_benchmark_price_return_labelling():
    fri,sat,mon = "2026-04-10","2026-04-11","2026-04-13"
    records = [event("deposit",fri,amount=100),benchmark(fri,10),
               event("deposit",sat,amount=20),benchmark(mon,20)]
    result = perf(records,mon)
    assert [r["benchmark_wealth"] for r in result["series"]] == [100,120,220]
    assert result["series"][-1]["benchmark_index"] == 200
    records[-1]["convention"] = "price"
    assert "inconsistent" in perf(records,mon)["benchmark"]["reason"]
    # Later observed levels cannot retrospectively stand in for Monday.
    records[-1] = benchmark("2026-04-15",20)
    result = perf(records,"2026-04-15")
    assert result["series"][-1]["benchmark_wealth"] is None
    assert "Missing eligible" in result["benchmark"]["reason"]


def test_delayed_and_missing_marks_do_not_fabricate_daily_returns():
    a,b,c = "2026-04-06","2026-04-07","2026-04-08"
    records = [event("deposit",a,amount=100),event("buy",a,instrument="F",quantity=1,price=100),
               event("mark",a,instrument="F",price=100,published=b),benchmark(a),benchmark(b),
               event("mark",c,instrument="F",price=110),benchmark(c)]
    result = perf(records,c)
    assert [r["portfolio_wealth"] for r in result["series"]] == [None,100,110]
    assert [r["portfolio_index"] for r in result["series"]] == [None,None,100]
    assert result["details"]["twr"]["start"] == c
    assert result["metrics"]["twr"] is None
    assert result["details"]["xirr"]["start"] == a
    assert result["metrics"]["xirr"] == pytest.approx(1.1**(365/2)-1)
    assert [r["benchmark_wealth"] for r in result["series"]] == [100,100,100]
    stale_result = perf(records,"2026-04-09")
    assert stale_result["metrics"]["xirr"] is None
    assert stale_result["series"][-1]["stale_marks"] == 1


def test_opening_unknown_basis_resets_measurable_period():
    a,b = "2026-04-06","2026-04-07"
    records = [event("opening",a,instrument="A",quantity=2),event("mark",a,instrument="A",price=50),
               event("mark",b,instrument="A",price=55),benchmark(a,10),benchmark(b,12)]
    result = perf(records,b)
    assert result["metrics"]["net_contributions"] == 0
    assert result["metrics"]["investment_pnl"] is None
    assert result["metrics"]["unrealised_pnl"] is None
    assert result["metrics"]["twr"] == pytest.approx(.1)
    assert result["series"][-1]["benchmark_wealth"] == 120


def test_intervening_flows_use_dietz_and_annualized_metrics_exclude_gap():
    a,b,c = "2026-04-06","2026-04-07","2026-04-10"
    records = [event("deposit",a,amount=100),event("buy",a,instrument="A",quantity=1,price=100),
               event("mark",a,instrument="A",price=100),event("deposit",b,amount=100),
               event("mark",c,instrument="A",price=120)]
    result = perf(records,c)
    assert result["metrics"]["twr"] == pytest.approx(20/(100+100*4/4))
    assert result["series"][-1]["daily_return"] is None
    assert result["metrics"]["volatility"] is None


def test_rolling_uses_twenty_one_consecutive_returns():
    start = date(2024,1,1)
    records, expected = [], []
    for k in range(40):
        day=start+timedelta(days=k)
        if day.weekday() >= 5: continue
        label=day.isoformat()
        if not records:
            records.extend([event("deposit",label,amount=100),event("buy",label,instrument="A",quantity=1,price=100)])
        price=100+len(expected)
        expected.append(price)
        records.append(event("mark",label,instrument="A",price=price))
    result=perf(records,records[-1]["date"])
    last=result["series"][-1]
    assert last["rolling_21"] == pytest.approx(expected[-1]/expected[-22]-1)
    assert last["rolling_63"] is None
    assert result["metrics"]["twr"] == pytest.approx(prod([1+r["daily_return"] for r in result["series"]])-1)
