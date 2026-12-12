"""Compare archived development targets with the trusted paper adapter on matching price prefixes."""
import argparse
from collections import Counter
from io import BytesIO
import json
import math
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

from capture import HERE, load
from evidence.storage import atomic_json, digest
from paper.accounting import account, target_orders
from paper.models import Bar, Deployment, StrategySpec
from paper.strategies import targets
from research.workspace import ResearchRequest


def frozen_run(study):
    study_result = json.loads((study/"result.json").read_bytes())
    prefix = "experiments/" + study_result["trial_id"] + "/"
    with ZipFile(study/"research-project.zip") as archive:
        manifest = json.loads(archive.read("manifest.json"))
        def read(name):
            raw = archive.read(prefix + name)
            if digest(raw) != manifest["files"][prefix + name]:
                raise ValueError("Invalid frozen research file: " + name)
            return raw
        result = json.loads(read("result.json"))
        data = read("targets.csv")
    if manifest["project_id"] != study_result["project_id"]:
        raise ValueError("Project identity differs from the historical study")
    frame = pd.read_csv(BytesIO(data), index_col=0, parse_dates=True, float_precision="round_trip")
    return study_result, result, frame, digest(data)


def scenario_account(capital, marks, invested):
    state = account(capital)
    state["marks"] = marks
    if invested:
        # Assign half the NAV equally using whole units. Leave the balance as settled cash.
        for symbol, price in marks.items():
            count = math.floor(capital / (2 * len(marks) * price))
            state["positions"][symbol] = {"quantity": count}
            state["cash"] -= count * price
    return state


def projected_orders(weights, state, cfg):
    """Independent projection of saved fractional targets into the declared whole-share account."""
    marked_value = {s:state["marks"][s] * p["quantity"] for s,p in state["positions"].items()}
    cash = state["cash"]
    nav = cash + sum(marked_value.values())
    gross_budget = nav * cfg.max_gross - sum(marked_value.values())
    costs = 1 + (cfg.slippage_bps + cfg.commission_bps) / 10_000
    sells, buys = [], []
    for symbol in sorted(cfg.universe):
        price = state["marks"][symbol]
        position = state["positions"].get(symbol, {}).get("quantity", 0)
        difference = math.floor(nav * weights[symbol] / price) - position
        cap = math.floor(cfg.max_order_notional / price)
        if difference < 0:
            quantity = min(-difference, cap)
            if quantity:
                sells.append((symbol, "SELL", quantity))
        elif difference > 0:
            room = min(gross_budget, nav * cfg.max_asset_weight - marked_value.get(symbol, 0))
            quantity = min(difference, cap, math.floor(max(0, room) / price), math.floor(cash / (price * costs)))
            if quantity:
                buys.append((symbol, "BUY", quantity))
                gross_budget -= quantity * price
                cash -= quantity * price * costs
    return sells + buys


def compare(archive, study):
    study_result, result, historical, target_hash = frozen_run(study)
    request = ResearchRequest.model_validate(result["request"])
    spec = StrategySpec(name=request.name, adapter="research", reference=study_result["trial_id"],
                        parameters=request.model_dump())
    cfg = Deployment(name=request.name, market="IN", currency="INR", provider="unconfigured",
        universe=request.symbols, capital=request.initial_capital, strategies=[spec], rebalance=request.rebalance,
        max_asset_weight=request.max_asset_weight, max_gross=request.max_gross_exposure,
        commission_bps=request.commission_bps, slippage_bps=request.slippage_bps, drawdown_limit=request.drawdown_limit)
    bundle = load(archive)
    manifest = json.loads((archive/"manifest.json").read_bytes())
    history = {}
    for symbol in cfg.universe:
        frame = bundle.ohlcv[symbol].loc[:historical.index[-1]]
        if not historical.index.equals(frame.index):
            raise ValueError("Historical decision and input dates differ")
        received = manifest["files"][symbol]["received_at"]
        # Use a common date-only timestamp convention for this adapter test, with the true later source receipt.
        bars = []
        for row in frame.itertuples():
            day = row.Index.date().isoformat()
            bars.append(Bar(symbol=symbol, session=day, start=day+"T00:00:00Z", end=day+"T23:59:59Z",
                            received_at=received, open=row.Open, high=row.High, low=row.Low,
                            close=row.Close, volume=row.Volume))
        history[symbol] = bars

    ledger = []
    counts = Counter()
    max_error = 0.
    for i, (day, frozen) in enumerate(historical.iterrows()):
        if day < pd.Timestamp(result["data"]["evaluation_start"]):
            continue
        observed = {s:bars[:i+1] for s,bars in history.items()}
        weights = targets(spec,observed,[],{"positions":{}})
        difference = max(abs(weights[s]-frozen[s]) for s in cfg.universe)
        if not np.isfinite(difference) or difference > 1e-12:
            raise ValueError(f"Target mismatch on {day.date()}: {difference}")
        max_error = max(max_error, difference)
        counts["positive_symbol_decisions"] += sum(w > 0 for w in weights.values())
        counts["all_cash_decisions"] += int(max(weights.values()) == 0)
        marks = {s:bars[-1].close for s,bars in observed.items()}
        cases = {}
        for label in ("settled_cash", "half_invested"):
            state = scenario_account(cfg.capital, marks, label == "half_invested")
            orders = target_orders(state, weights, cfg)
            actual = [(o["symbol"],o["side"],o["quantity"]) for o in orders]
            if actual != projected_orders(frozen, state, cfg):
                raise ValueError(f"Whole-share intention mismatch on {day.date()} for {label}")
            counts.update(order["side"].lower() + "_intentions" for order in orders)
            cases[label] = orders
        ledger.append(dict(date=day.date().isoformat(), maximum_weight_error=difference, orders=cases))
    if len(ledger) != len(historical) - result["data"]["warmup_observations"]:
        raise ValueError("Incomplete post-warmup comparison")
    summary = dict(project_id=study_result["project_id"],trial_id=study_result["trial_id"],targets_sha256=target_hash,
        ledger_sha256=digest(ledger), first_decision=ledger[0]["date"],last_decision=ledger[-1]["date"],
        decisions=len(ledger),symbols=len(cfg.universe),weight_comparisons=len(ledger)*len(cfg.universe),
        maximum_absolute_weight_difference=max_error, absolute_tolerance=1e-12,
        whole_share_account_comparisons=2*len(ledger),**counts,
        assumptions="Same retrospectively adjusted input units for both adapters. Two independent account snapshots per date. "
                    "Virtual INR 100,000, no leverage or reuse of sale proceeds. Integer intentions only; no fills.",
        prospective_observations=0)
    reference = HERE/"parity.json"
    if reference.exists() and summary != json.loads(reference.read_bytes()):
        raise ValueError("Saved parity evidence differs")
    atomic_json(study/"parity-ledger.json", ledger)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path,required=True)
    parser.add_argument("--study",type=Path,required=True)
    args = parser.parse_args()
    print(json.dumps(compare(args.archive,args.study),indent=2))
