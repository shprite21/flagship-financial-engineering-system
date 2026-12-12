"""Historical allocation comparison on a dated, bounded security universe."""
from datetime import date, datetime, timedelta
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from evidence.storage import digest
from .equity_account import AccountConfig, simulate_account
from .membership import MembershipBook


POLICIES = ("static", "macro", "regime", "combined")


class DatedAllocationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    history_id: str = ""
    initial_cash: float = Field(100000, ge=100, le=1e9)
    commission_bps: float = Field(2, ge=0, le=50)
    slippage_bps: float = Field(3, ge=0, le=50)
    maximum_gross: float = Field(1, gt=0, le=1)
    payroll_threshold_thousands: float = Field(1000, ge=-100000, le=100000)
    maximum_release_age_days: int = Field(45, ge=1, le=180)
    regime_lookback: int = Field(5, ge=1, le=126)
    normal_exposure: float = Field(.8, gt=0, le=1)
    defensive_exposure: float = Field(.4, ge=0, le=1)
    sizing: Literal["equal", "inverse_volatility"] = "equal"

    @model_validator(mode="after")
    def constraints(self):
        if self.defensive_exposure > self.normal_exposure:
            raise ValueError("Defensive exposure exceeds normal exposure")
        if self.sizing == "inverse_volatility" and self.regime_lookback < 3:
            raise ValueError("Inverse volatility requires at least three prior returns")
        return self


def payroll_at(releases, cutoff, max_age):
    visible = [r for r in releases if datetime.fromisoformat(r["available_at"]) <= cutoff]
    if not visible:
        return dict(status="no release", value=None)
    release = max(visible, key=lambda r: datetime.fromisoformat(r["available_at"]))
    period = max(release["values"])
    if release["values"][period] is None:
        return dict(status="missing value", value=None, period=period, available_at=release["available_at"])
    first = min(datetime.fromisoformat(r["available_at"]) for r in visible
                if period in r["values"] and r["values"][period] is not None)
    end = (date.fromisoformat(period + "-01") + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    age = max((cutoff.date()-end).days, (cutoff.date()-first.date()).days)
    return dict(period=period, value=release["values"][period], status="eligible" if age <= max_age else "stale",
                available_at=release["available_at"], first_seen_in_archive=first.isoformat(),
                age_days=age, source=release["source"], visible_estimates=release["values"])


def paired_intervals(differences):
    """Resample within each fold to preserve pairing, fold sizes and account resets."""
    rows = []
    for block in (2, 4):
        rng = np.random.default_rng(1729)
        sums = np.zeros(1999)
        for sequence in differences:
            n = len(sequence)
            if n < block:
                break
            starts = rng.integers(n, size=(len(sums), (n+block-1)//block))
            indices = (starts[:, :, None] + np.arange(block)) % n
            sums += sequence[indices.reshape(len(sums), -1)[:, :n]].sum(axis=1)
        else:
            total = sum(map(len, differences))
            lo, hi = np.quantile(sums / total, [.025, .975])
            rows.append(dict(block_sessions=block, observations=total, lower_95=float(lo), upper_95=float(hi),
                             mean_daily_net_difference=float(np.concatenate(differences).mean())))
    return rows


def allocation_decision(config, prices, idx, active, payroll):
    budgets = np.zeros(prices.shape[1])
    trailing = prices[idx-config.regime_lookback:idx+1, active] if idx >= config.regime_lookback else None
    trend = None
    sizing_status = "empty universe"
    if active:
        budgets[active] = 1 / len(active)
        sizing_status = "equal"
        if trailing is not None:
            trend = float(np.mean(trailing[-1] / trailing[0] - 1))
        if config.sizing == "inverse_volatility":
            sigma = np.diff(np.log(trailing), axis=0).std(axis=0, ddof=1) if trailing is not None else None
            if sigma is None or np.any(sigma < 1e-12):
                budgets[:] = 0
                sizing_status = "cash: insufficient volatility history"
            else:
                budgets[active] = (1/sigma) / (1/sigma).sum()
                sizing_status = "inverse volatility"
    macro = payroll["status"] == "eligible" and payroll["value"] < config.payroll_threshold_thousands
    regime = trend is not None and trend < 0
    exposures = dict(zip(POLICIES, (config.defensive_exposure if triggered else config.normal_exposure
                                    for triggered in (False, macro, regime, macro or regime))))
    # Independent portfolio risk gate on the requested exposure. The account rechecks at fill.
    weights = {policy: budgets * min(exposure, config.maximum_gross) for policy, exposure in exposures.items()}
    return weights, dict(regime_return=trend, macro_defensive=macro, regime_defensive=regime,
                         sizing_status=sizing_status, **{p: float(w.sum()) for p,w in weights.items()})


def dated_allocation(config, history, frame, cancel=lambda: False, progress=lambda *_: None):
    source = history["source"]
    if source.get("kind") != "Dated payroll and Dow energy archive" or history.get("synthetic"):
        raise ValueError("Select the Dow energy archive imported by the dated allocation study runner")
    protocol, archive = source["protocol"], source["archive"]
    assets = history["assets"]
    ids = [protocol["instruments"][symbol] for symbol in assets]
    prices = frame[assets].to_numpy(float)
    dates = frame.date.tolist()
    clocks = [datetime.fromisoformat(t) for t in source["session_closes"]]
    book = MembershipBook(archive["events"], ids)
    result = {"Policy comparisons": {"trials": []}, "Decision coverage": {"decisions": [], "membership": []}}
    paired = {}
    charts = []
    for fold, (start, stop) in enumerate(protocol["windows"], 1):
        first, last = dates.index(start), dates.index(stop)
        targets = {p: np.zeros((len(dates), 1, len(ids))) for p in POLICIES}
        coverage = result["Decision coverage"]
        for i in range(first, last):
            if cancel():
                raise InterruptedError()
            # Only information public by this decision may determine eligibility at the scheduled fill.
            ledger = book.ledger(clocks[i+1], clocks[i])
            if any(r["state"] in {"unknown","delisted","suspended"} for r in ledger):
                raise ValueError("Incomplete membership or untradable exit requires a separate valuation ledger")
            active = [a for a,r in enumerate(ledger) if r["eligible"]]
            payroll = payroll_at(archive["releases"], clocks[i], config.maximum_release_age_days)
            weights, decision = allocation_decision(config, prices, i, active, payroll)
            for p in POLICIES:
                targets[p][i, 0] = weights[p]
            coverage["membership"].extend(ledger)
            coverage["decisions"].append(dict(fold=fold, date=dates[i], fill_session=dates[i+1],
                                              eligible_assets=", ".join(assets[a] for a in active),
                                              payroll=payroll, **decision))
        for multiplier in (1, 2):
            account = AccountConfig(initial_cash=config.initial_cash, maximum_gross=config.maximum_gross,
                                    commission_bps=config.commission_bps*multiplier,
                                    slippage_bps=config.slippage_bps*multiplier)
            panel = [dict(date=d) for d in dates[first:last+1]]
            label = f"Window {fold} at {multiplier}× costs"
            returns = {}
            for policy in POLICIES:
                ledger = simulate_account(prices, dates, targets[policy], [policy], assets, account,
                                          start=first, stop=last, cancel=cancel)
                nav = np.array([r["equity"] for r in ledger["equity"]])
                returns[policy] = np.diff(nav) / nav[:-1]
                for r,v in zip(panel,nav):
                    r[policy] = float(v)
                m = ledger["metrics"]
                turnover = sum(abs(t["quantity"])*t["price"] for t in ledger["trades"] if t["accepted"])
                if policy == "static":
                    static_return, static_dd = m["total_return"], m["max_drawdown_percent"]
                result["Policy comparisons"]["trials"].append(dict(window=fold, first=start, last=stop,
                    cost_multiplier=multiplier, policy=policy, decisions=last-first, net_return=m["total_return"],
                    return_minus_static=m["total_return"]-static_return, max_drawdown_percent=m["max_drawdown_percent"],
                    drawdown_difference_pp=m["max_drawdown_percent"]-static_dd, turnover_on_initial_nav=turnover/config.initial_cash,
                    commission=m["commission"], slippage=m["slippage"], rejected=m["rejected_rebalances"]))
                section = result.setdefault(label, {"wealth": panel, "trades": [], "account_marks": []})
                section["trades"].extend(ledger["trades"])
                section["account_marks"].extend(dict(policy=policy, **r) for r in ledger["equity"])
            for policy in POLICIES[1:]:
                paired.setdefault((multiplier, policy), []).append(returns[policy]-returns["static"])
            charts.append(dict(section=label, table="wealth", x="date", keys=list(POLICIES), label=label+" · USD"))
        progress(fold, len(protocol["windows"]))
    result["Paired uncertainty"] = dict(intervals=[
        dict(cost_multiplier=m, policy=p, **row) for (m,p), series in paired.items() for row in paired_intervals(series)])
    result["Data integrity"] = dict(checks=source["integrity_checks"], releases=archive["releases"],
                                   metrics={"classification": "Partially verified", "protocol_sha256": digest(protocol)})
    return dict(name="Dow energy allocation with dated payroll releases", synthetic=False, results=result,
                charts=charts, limitations=history["limitations"], components=dict(
                    alpha={"threshold_thousands":config.payroll_threshold_thousands,"regime_lookback":config.regime_lookback},
                    sizing={"method":config.sizing,"normal":config.normal_exposure,"defensive":config.defensive_exposure},
                    execution={"account":"next-close whole shares","commission_bps":config.commission_bps,"slippage_bps":config.slippage_bps},
                    risk={"gross_limit":config.maximum_gross,"direction":"long only","funding":"cash"}))
