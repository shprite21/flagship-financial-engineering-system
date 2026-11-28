"""Offline five-portfolio comparison using only fictitious INR ledger entries."""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ENGINE = Path(__file__).resolve().parents[2]/"apps"/"engine"
sys.path.insert(0, str(ENGINE))
from personal_portfolio.service import analyze


def inputs():
    rng = np.random.default_rng(27611)
    dates = pd.bdate_range("2002-01-02", periods=130).strftime("%Y-%m-%d").tolist()
    base = rng.normal(.0002,.009,len(dates))
    prices = np.array([100.,70.]) * np.exp(np.cumsum(
        np.column_stack([base+rng.normal(.0001,.011,len(base)), .3*base+rng.normal(.0002,.006,len(base))]),axis=0))
    records = []
    def add(kind,dt,**extra):
        records.append(dict(kind=kind,date=dt,account="Fictitious demo",id=f"demo-{len(records)}",**extra))
    start = dates[80]
    for i,dt in enumerate(dates):
        add("session",dt)
        for j,symbol in enumerate(("SYN-A","SYN-B")):
            value = f"{prices[i,j]:.6f}"
            add("mark",dt,instrument=symbol,price=value,wrapper="stock",convention="raw")
            add("return_level",dt,instrument=symbol,price=value,wrapper="stock",convention="synthetic distribution-free")
            if dt == start:
                add("opening",dt,instrument=symbol,quantity=str(30+20*j),wrapper="stock",basis=str((30+20*j)*float(value)))
        if dt == start:
            add("opening_cash",dt,amount="20000")
        if i == 91:
            add("deposit",dt,amount="3000")
        if i == 117:
            add("withdrawal",dt,amount="250")
    return dict(records=records,batches=[],review=[],reconstruction={}), dict(counterfactual_start=start,as_of=dates[-1])


if __name__ == "__main__":
    synthetic, params = inputs()
    comparison = analyze(synthetic,params)["counterfactual"]
    if comparison["status"] != "available":
        raise RuntimeError(comparison["reason"])
    print(json.dumps(dict(source="Synthetic seeded INR example, weekday session labels",
                          opening_inr=comparison["opening_nav"], start=comparison["start"], end=comparison["end"],
                          sessions=comparison["sessions"], flows=comparison["flows"], net_pnl_inr=comparison["net_pnl"],
                          costs_inr=comparison["simulated_costs"]),indent=2))
