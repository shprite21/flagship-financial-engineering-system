from copy import deepcopy
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
import json

from personal_portfolio.account import history
from personal_portfolio.counterfactual import CashAccount, compare


def sample(n=107):
    days = pd.bdate_range("2002-01-02",periods=n).strftime("%Y-%m-%d").tolist()
    records = []
    def add(kind,dt,**values):
        records.append(dict(kind=kind,account="Synthetic",id=str(len(records)),date=dt,**values))
    for index,dt in enumerate(days):
        add("session",dt)
        for j,instrument in enumerate(["SYN-A","SYN-B"]):
            for kind in ["mark","return_level"]:
                add(kind,dt,instrument=instrument,price=str((100,50)[j]),wrapper="stock")
            if index == 80:
                add("opening",dt,instrument=instrument,quantity="2",wrapper="stock",basis="50")
        if index == 80:
            add("opening_cash",dt,amount="9700")  # opening wealth exactly INR 10,000
        if index == 83:
            add("deposit",dt,amount="1000")
    return days,records


def run(days,records):
    return compare(history(records,days[-1]),records,days,[],days[80],days[-1])


def test_frozen_quantities_flow_and_cost_ledger():
    days,records=sample()
    result=run(days,records)
    rows=result["series"]
    assert result["opening_nav"]==10000 and len(rows)==len(days)-80
    assert rows[0]["passive"]==rows[0]["actual"]==10000
    assert rows[1]["actual"]==10000
    # Each 45% allocation buys 45 and 90 shares. Gross INR 9,000.
    charge=9000*.0003+9000*1.0003*.0002
    assert rows[1]["passive"]==pytest.approx(10000-charge)
    assert rows[3]["actual"]==11000 and result["net_pnl"]["actual"]==0
    for p in ("passive","optimized","tail_constrained","regime_aware"):
        assert result["net_pnl"][p]==pytest.approx(-sum(result["simulated_costs"][p].values()))
    assert result["flows"]==[{"date":days[83],"amount":1000}]
    assert all(t["decision"]<t["date"] and all(isinstance(x,int) for x in t["quantity"]) for t in result["trades"])


def test_future_mark_and_later_acquisition_do_not_enter_prior_decisions():
    days,records=sample()
    prior=run(days,records)
    changed=deepcopy(records)
    for r in changed:
        if r["kind"] in ("mark","return_level") and r.get("instrument")=="SYN-A" and r["date"]==days[-2]:
            r["price"]="300"
    for kind,extra in (("buy",dict(quantity="1",price="10",wrapper="stock")),("mark",dict(price="10"))):
        changed.append(dict(kind=kind,id=f"extra-{kind}",date=days[-1],instrument="SYN-C",account="Synthetic",**extra))
    alternate=run(days,changed)
    assert alternate["refits"]==prior["refits"]
    assert alternate["series"][:-2]==prior["series"][:-2]
    assert alternate["assets"]==["SYN-A","SYN-B"]


def test_missing_session_and_nontradable_adjusted_values_block_comparison():
    days,records=sample()
    removed=[r for r in records if not (r["kind"]=="mark" and r["date"]==days[-2] and r.get("instrument")=="SYN-A")]
    assert run(days,removed)["status"]=="unavailable"
    for r in records:
        if r["kind"]=="return_level" and r["date"]==days[-1]:
            r["price"]=str(Decimal(r["price"])*2)
    assert "diverge" in run(days,records)["reason"]


def test_sales_settle_next_session_and_unfunded_withdrawal_fails():
    account=CashAccount(1000.,2)
    px=np.array([100.,50.])
    account.target=np.array([9,0])
    assert account.close(px)==[9,0]
    account.target=np.array([0,15])
    assert account.close(px)==[-9,1]
    with pytest.raises(ValueError,match="withdrawal"):
        account.flow(-100.)
    assert account.close(px)==[0,14]
    assert account.cash>=0 and account.receivable==0 and account.units.tolist()==[0,15]


def test_offsession_cash_flow_retains_date():
    days,records=sample()
    weekend=next((pd.Timestamp(d)+pd.Timedelta(days=1)).date().isoformat() for d in days[81:-2] if pd.Timestamp(d).dayofweek==4)
    records.append(dict(kind="deposit",amount="77",account="Synthetic",date=weekend,id="weekend"))
    result=run(days,records)
    assert {"date":weekend,"amount":77} in result["flows"]
    assert result["net_pnl"]["actual"]==0


def test_private_report_saves_and_replays_matched_policies(tmp_path,monkeypatch):
    from personal_portfolio import service
    from personal_portfolio.store import Ledger
    days,records=sample()
    inputs=dict(records=records,batches=[],review=[],reconstruction={})
    monkeypatch.setattr(service,"read_inputs",lambda _: inputs)
    ledger=Ledger(tmp_path)
    saved=service.save_report(ledger,dict(as_of=days[-1],counterfactual_start=days[80]))
    with ledger.db() as conn:
        row=conn.execute("SELECT body,manifest,markdown FROM reports WHERE id=?",(saved["id"],)).fetchone()
    actual=json.loads(row["body"])["counterfactual"]
    assert actual["status"]=="available" and actual["sessions"]==len(days)-80
    assert "Session closing wealth in INR" in row["markdown"]
    assert service.reproduce(json.loads(row["manifest"]))["counterfactual"]==actual
