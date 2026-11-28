"""Cash-flow-matched alternatives funded at the observed whole-account opening NAV."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time
from zoneinfo import ZoneInfo

import numpy as np

from qresearch.allocation_study import AllocationConfig, budgeted, conditional_mass, mean_variance, moments


POLICIES = ("passive", "optimized", "tail_constrained", "regime_aware")
LOOKBACK = 80
REFIT = 21
FEE = 2 / 10000
SLIPPAGE = 3 / 10000


def _weights(returns: np.ndarray) -> dict:
    c = AllocationConfig(training_returns=LOOKBACK, refit_every=REFIT)
    mass = np.full(len(returns), 1 / len(returns))
    mu, cov = moments(returns, mass)
    optimized = mean_variance(mu, cov, c.risk_aversion)
    _, conditional = conditional_mass(returns)
    state_mu, state_cov = moments(returns, conditional)
    regime = mean_variance(state_mu, state_cov, c.risk_aversion)
    return dict(passive=np.full(len(mu), c.risky_fraction / len(mu)), optimized=c.risky_fraction * optimized,
                tail_constrained=budgeted(optimized, returns, mass, c), regime_aware=budgeted(regime, returns, conditional, c))


def _market_panel(records, assets, dates):
    wanted = set(assets)
    selected = set(dates)
    panel = defaultdict(dict)
    india = ZoneInfo("Asia/Kolkata")
    for r in records:
        asset, dt, kind = r.get("instrument"), r["date"], r["kind"]
        if dt not in selected or asset not in wanted or kind not in ("mark", "return_level"):
            continue
        if r.get("published"):
            receipt = datetime.fromisoformat(r["published"])
            if receipt.tzinfo is None or receipt.astimezone(india) > datetime.combine(datetime.fromisoformat(dt).date(), time(15,30), india):
                continue
        value = float(r["price"])
        if not np.isfinite(value) or value <= 0:
            raise ValueError(f"Invalid {kind} on {dt}")
        prior = panel[kind,dt].get(asset)
        if prior is not None and value != prior:
            raise ValueError(f"Conflicting {kind} records on {dt}")
        panel[kind,dt][asset] = value
    return panel


def _row(panel, key, dt, assets):
    values = panel[key,dt]
    if any(a not in values for a in assets):
        raise ValueError(f"Missing a decision-close {key} for the opening basket on {dt}")
    return np.array([values[a] for a in assets])


class CashAccount:
    """Whole-share targets with fully funded purchases and next-session sale settlement."""
    def __init__(self, opening, count):
        self.cash = float(opening)
        self.receivable = 0.
        self.units = np.zeros(count, dtype=np.int64)
        self.target = self.units.copy()
        self.fees = self.slippage = 0.

    def flow(self, amount):
        if self.cash + amount < -1e-8:
            raise ValueError("A dated withdrawal exceeds settled policy cash")
        self.cash += amount

    def mark(self, closes):
        return float(self.cash + self.receivable + self.units @ closes)

    def close(self, prices):
        self.cash += self.receivable
        self.receivable = 0.
        sells = np.maximum(self.units-self.target, 0)
        wants = np.maximum(self.target-self.units, 0)
        ask = prices * (1+SLIPPAGE)
        bid = prices * (1-SLIPPAGE)
        cost = float(wants @ ask) * (1+FEE)
        buys = wants if cost <= max(self.cash,0.) else np.floor(wants * max(self.cash,0.)/cost).astype(np.int64)
        bought, sold = float(buys @ ask), float(sells @ bid)
        self.cash -= bought * (1+FEE)
        self.receivable = sold * (1-FEE)
        self.units += buys-sells
        self.fees += (bought+sold)*FEE
        self.slippage += float((buys+sells) @ prices)*SLIPPAGE
        return (buys-sells).tolist()

    def freeze(self, weights, prices):
        target = self.mark(prices) * weights / prices
        if not np.isfinite(target).all() or np.any(target > 1e12):
            raise ValueError("Target exceeds whole-share numerical bounds")
        self.target = np.floor(target).astype(np.int64)


def compare(timeline, records, sessions, checks, start, end):
    """A caller-chosen starting close fixes the universe. Coverage failures invalidate the window."""
    unavailable = dict(status="unavailable", start=start, end=end)
    if not start:
        return {**unavailable, "reason":"Choose the opening session before comparing policies"}
    sessions = sorted(set(d for d in (sessions or []) if d <= end))
    if start not in sessions or end not in sessions or start >= end:
        return {**unavailable,"reason":"Opening and ending dates must be distinct, ordered sessions on a supplied or supported exchange calendar"}
    pos = sessions.index(start)
    if pos < LOOKBACK:
        return {**unavailable,"reason":f"Require {LOOKBACK} preceding return intervals from the exchange-session calendar"}
    window = sessions[pos:]
    if len(window) > 1251:
        return {**unavailable,"reason":"Select at most 1,250 subsequent exchange sessions"}
    if any(d not in timeline or timeline[d]["nav"] is None or timeline[d]["nav"] <= 0 or
           timeline[d]["stale"] or timeline[d]["issues"] or
           any(h["mark_date"] != d or h["units"] < 0 for h in timeline[d]["holdings"]) for d in window):
        return {**unavailable,"reason":"Every session requires a positive, fully marked whole-account NAV with resolved ledger issues"}
    if any(c["status"] != "matched" and start <= c["date"] <= end for c in checks):
        return {**unavailable,"reason":"Resolve the unavailable or differing independent statement checks in the evaluation window"}
    if any(start < r["date"] <= end and r["kind"] in ("opening","opening_cash","reversal") for r in records):
        return {**unavailable,"reason":"A subsequent opening or correction changes the account boundary in this window"}
    opening = timeline[start]
    assets = sorted({h["instrument"] for h in opening["holdings"] if h["wrapper"] in ("listed","stock","etf") and h["units"] > 0})
    if not 2 <= len(assets) <= 12:
        return {**unavailable,"reason":"The opening account requires 2–12 distinct held listed stocks or ETFs"}
    grid = sessions[pos-LOOKBACK:]
    by_id = {r.get("id"):r for r in records if r.get("id")}
    if any(r["kind"] == "reversal" and r["date"] <= end and
           (original := by_id.get(r.get("reference"), {})).get("date","") >= grid[0] and
           original.get("instrument") in assets and original.get("kind") in ("mark","return_level") for r in records):
        return {**unavailable,"reason":"Research marks have a correction in the model window. Supply a clean point-in-time vintage"}
    # Raw close plus adjusted return identifies unsupported distributions/splits.
    # The account uses tradable share units only where both series reconcile.
    try:
        panel = _market_panel(records,assets,grid)
        levels = np.stack([_row(panel,"return_level",d,assets) for d in grid])
        raw = np.stack([_row(panel,"mark",d,assets) for d in window])
        total_returns = levels[1:]/levels[:-1]-1
        ratios = raw[1:]/raw[:-1]-1
        bad = np.where(~np.isclose(ratios,total_returns[LOOKBACK:],rtol=1e-7,atol=1e-7))[0]
        if len(bad):
            raise ValueError(f"Raw and total returns diverge on {window[bad[0]+1]}. This simulator requires a window free of basket corporate actions")
        if any(r["kind"] in ("split","bonus","reorganisation","dividend") and
               r.get("instrument") in assets and start < r["date"] <= end for r in records):
            raise ValueError("A recorded basket corporate action requires a different evaluation window")
        seed = float(opening["nav"])
        books = {key:CashAccount(seed,len(assets)) for key in POLICIES}
        flows = [(d,float(s["flow"])) for d,s in sorted(timeline.items()) if start < d <= end and s["flow"]]
        rows, fills, decisions = [], [], []
        flow_index = 0
        for j,dt in enumerate(window):
            while flow_index < len(flows) and flows[flow_index][0] < dt:
                for book in books.values():
                    book.flow(flows[flow_index][1])
                flow_index += 1
            if j:
                for policy,book in books.items():
                    trade = book.close(raw[j])
                    if any(trade):
                        fills.append(dict(policy=policy,decision=window[j-1],date=dt,quantity=trade))
            if flow_index < len(flows) and flows[flow_index][0] == dt:
                for book in books.values():
                    book.flow(flows[flow_index][1])
                flow_index += 1
            rows.append(dict(date=dt,actual=float(timeline[dt]["nav"]),**{p:b.mark(raw[j]) for p,b in books.items()}))
            if j == len(window)-1:
                break
            if j % REFIT == 0:
                weights = _weights(total_returns[j:j+LOOKBACK])
                decisions.append(dict(date=dt,formation_first=grid[j],weights={p:w.tolist() for p,w in weights.items()}))
            for p,book in books.items():
                book.freeze(weights[p],raw[j])
    except ValueError as error:
        return {**unavailable,"reason":str(error)}
    return dict(status="available",start=start,end=end,assets=assets,sessions=len(window),opening_nav=seed,
                flows=[dict(date=d,amount=f) for d,f in flows],series=rows,refits=decisions,trades=fills,
                simulated_costs={p:dict(fees=b.fees,slippage=b.slippage) for p,b in books.items()},
                net_pnl={p:rows[-1][p]-seed-sum(f for _,f in flows) for p in ("actual",*POLICIES)},
                method="Retrospective INR wealth. Opening-date listed holdings set the universe. Each alternative starts with the same cash endowment. Daily targets execute at the next session close. All external flows retain their ledger date. Costs are 2 bp commission and 3 bp adverse slippage per traded rupee. Sales settle one session later.")
