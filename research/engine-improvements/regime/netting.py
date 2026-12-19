"""Audit research-only execution savings from netting existing FES sleeve fills."""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from math import fsum, isclose, isfinite, sqrt
from pathlib import Path
from random import Random
from statistics import mean, stdev
import sys

ROOT = Path(__file__).resolve().parents[3]
ASSETS = ("KO", "XOM", "JPM", "MSFT", "JNJ", "WMT")
TRAINING = 504
START, END = "2026-01-02", "2026-11-30"
XNYS_CLOSED = frozenset(("2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
                         "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26"))
TRADING = "disabled"
METHOD = "fixed-accepted-fills-no-reinvestment-v1"


def _day(value):
    if type(value) is not str or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Expected canonical ISO session date")
    return value


def _near(a, b):
    return isclose(a, b, rel_tol=1e-10, abs_tol=1e-7)


def _equals(a, b, field, day):
    if not _near(float(a), float(b)):
        raise ValueError(f"{day}: {field} does not reconcile")


def _cost(qty, mark, commission, slippage):
    direction = (qty > 0) - (qty < 0)
    exec_px = mark * (1 + direction * slippage)
    return exec_px, abs(qty) * exec_px * commission, abs(qty) * mark * slippage


def net_path(account, marks):
    """Reconcile the original accepted trades, then remove internal friction."""
    cfg = account["configuration"]
    days = [_day(row["date"]) for row in account["equity"]]
    if len(days) < 2 or days != sorted(set(days)) or set(marks) != set(days):
        raise ValueError("Daily account rows and marks must match, without gaps or duplicates")
    marks_by_day = [marks[d] for d in days]
    assets = tuple(sorted(marks_by_day[0]))
    if not assets or any(set(row) != set(assets) or any(not isfinite(px) or px <= 0 for px in row.values())
                         for row in marks_by_day):
        raise ValueError("Complete, positive close marks required on every session")
    previous = dict(zip(days[1:], days[:-1]))
    c, s = (cfg[k] / 10_000 for k in ("commission_bps", "slippage_bps"))
    borrow_rate = cfg["annual_borrow_rate"] / cfg["annualization"]
    if not (0 <= min(c, s, borrow_rate) and max(c, s, borrow_rate) <= 1):
        raise ValueError("Invalid transaction cost or borrow rules")
    by_date = defaultdict(list)
    seen = set()
    for trade in account["trades"]:
        d, origin, asset, sleeve, qty = (trade[k] for k in ("date", "signal_date", "asset", "strategy", "quantity"))
        key = (d, asset, sleeve)
        if (previous.get(d) != origin or origin is None or asset not in assets or type(qty) is not int or qty == 0
                or key in seen or type(trade["accepted"]) is not bool):
            raise ValueError("Expected at most one whole-share decision per sleeve/asset and next-close fill")
        seen.add(key)
        if trade["accepted"]:
            by_date[d].append(trade)
        else:
            for k in ("commission", "slippage", "cash_flow"):
                _equals(trade[k], 0, k, d)

    initial = float(cfg["initial_cash"])
    if not isfinite(initial) or initial <= 0:
        raise ValueError("Positive initial cash required")
    original_cash = net_cash = initial
    positions = dict.fromkeys(assets, 0)
    sleeves = defaultdict(int)
    gross_fee = gross_slip = gross_borrow = 0.0
    net_fee = net_slip = net_borrow = 0.0
    gross_notional = net_notional = 0.0
    rows = []
    for i, row in enumerate(account["equity"]):
        day, prices = days[i], marks_by_day[i]
        if i:
            old = marks_by_day[i - 1]
            gb = borrow_rate * fsum(max(-q, 0) * old[a] for (_, a), q in sleeves.items())
            nb = borrow_rate * fsum(max(-q, 0) * old[a] for a, q in positions.items())
            original_cash -= gb
            net_cash -= nb
            gross_borrow += gb
            net_borrow += nb
        changes = defaultdict(int)
        for t in by_date[day]:
            a, q = t["asset"], t["quantity"]
            px, fee, slip = _cost(q, prices[a], c, s)
            for key, expected in (("price", px), ("commission", fee), ("slippage", slip),
                                  ("cash_flow", -q * px - fee)):
                _equals(t[key], expected, key, day)
            original_cash += -q * px - fee
            gross_fee += fee
            gross_slip += slip
            gross_notional += abs(q) * prices[a]
            changes[a] += q
            sleeves[t["strategy"], a] += q
        for a, q in changes.items():
            px, fee, slip = _cost(q, prices[a], c, s)
            net_cash += -q * px - fee
            positions[a] += q
            net_fee += fee
            net_slip += slip
            net_notional += abs(q) * prices[a]
        if row["positions"] != positions:
            raise ValueError(f"{day}: accepted quantities do not reproduce positions")
        marked = fsum(q * prices[a] for a, q in positions.items())
        equity = original_cash + marked
        alternative = net_cash + marked
        for field, expected in (("cash", original_cash), ("equity", equity), ("commission", gross_fee),
                                ("slippage", gross_slip), ("borrow", gross_borrow)):
            _equals(row[field], expected, field, day)
        savings = (gross_fee - net_fee) + (gross_slip - net_slip) + (gross_borrow - net_borrow)
        _equals(alternative - equity, savings, "cost savings", day)
        if equity <= 0 or alternative <= 0 or savings < -1e-7:
            raise ValueError(f"{day}: nonpositive capital or inconsistent costs")
        rows.append(dict(date=day, gross_sleeve_equity=equity, netted_equity=alternative, cumulative_savings=savings))
    return dict(rows=rows, gross=dict(commission=gross_fee, slippage=gross_slip, borrow=gross_borrow,
                                     reference_notional=gross_notional),
                netted=dict(commission=net_fee, slippage=net_slip, borrow=net_borrow, reference_notional=net_notional))


def _returns(values):
    return [b / a - 1 for a, b in zip(values, values[1:])]


def _sharpe(returns, annualization):
    s = stdev(returns) if len(returns) > 1 else 0
    return sqrt(annualization) * mean(returns) / s if s > 1e-12 else None


def _metrics(values, annualization):
    n = len(values) - 1
    peak = values[0]
    dd = 0
    for v in values:
        peak = max(peak, v)
        dd = min(dd, v / peak - 1)
    return dict(sessions=n, annual_sharpe=_sharpe(_returns(values), annualization),
                total_return=values[-1] / values[0] - 1, drawdown=dd)


def _intervals(base, alt, ann, seed=1729, replicates=3999, block=20):
    # Pair the rows before resampling; no i.i.d. return assumption.
    if len(base) != len(alt) or len(base) < 3 * block:
        return dict(reason="Fewer than three full chronological blocks")
    n = len(base)
    rng = Random(seed)
    values, new_sharpes, new_returns = [], [], []
    for _ in range(replicates):
        paths = [rng.randrange(n) for _ in range((n + block - 1) // block)]
        seq = [(start + offset) % n for start in paths for offset in range(block)][:n]
        a = [alt[i] for i in seq]
        s = _sharpe(a, ann)
        b = _sharpe([base[i] for i in seq], ann)
        if s is not None and b is not None:
            values.append(s - b)
            new_sharpes.append(s)
        capital = 1.0
        for v in a:
            capital *= 1 + v
        new_returns.append(capital - 1)
    def limits(series):
        if len(series) < .95 * replicates:
            return None
        series.sort()
        return [series[int(.0125 * (len(series) - 1))], series[int(.9875 * (len(series) - 1))]]
    return dict(block=block, replicates=replicates, valid_sharpe=len(values),
                confidence=.975, delta_sharpe=limits(values), netted_sharpe=limits(new_sharpes),
                netted_return=limits(new_returns), scope="Conditional on fixed fills and realized sample")


def report(path, annualization=252):
    gross = [r["gross_sleeve_equity"] for r in path["rows"]]
    netted = [r["netted_equity"] for r in path["rows"]]
    b = _metrics(gross, annualization)
    a = _metrics(netted, annualization)
    uncertainty = _intervals(_returns(gross), _returns(netted), annualization)
    return dict(gross_sleeves=b, netted_sleeves=a, uncertainty=uncertainty,
                end_cash_savings=path["rows"][-1]["cumulative_savings"],
                gross_costs=path["gross"], netted_costs=path["netted"])


def archive(path):
    groups = defaultdict(list)
    with path.open(newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["study"] == "regime":
                groups[r["policy"]].append((_day(r["date"]), float(r["net_return"])))
    if set(groups) != {"baseline", "candidate"} or not groups["baseline"]:
        raise ValueError("Missing archived comparison")
    dates = [d for d, _ in groups["baseline"]]
    if not dates or dates != sorted(set(dates)) or dates != [d for d, _ in groups["candidate"]]:
        raise ValueError("Mismatched archived dates")
    results = {}
    for name, rows in groups.items():
        capital = [1.0]
        for _, change in rows:
            if not isfinite(change) or change <= -1:
                raise ValueError("Invalid archived return")
            capital.append(capital[-1] * (1 + change))
        results[name] = _metrics(capital, 252)
    return dict(classification="published-reference-comparison-only", method=METHOD, execution=TRADING,
                initial_session=dates[0], final_session=dates[-1], static=results["baseline"],
                original_hmm=results["candidate"], netted_hmm=None,
                blocker="Public ledger has no accepted quantities, per-sleeve holdings, or same-asset offsets")


def load_panel(path, manifest_path):
    """Load a dated, user-supplied total-return panel with an explicit completeness receipt."""
    info = json.loads(manifest_path.read_text(encoding="utf-8"))
    hash_of_panel = sha256(path.read_bytes()).hexdigest()
    start = datetime.fromisoformat(info["captured_at"])
    if (info["sha256"] != hash_of_panel or info["currency"] != "USD" or
            info["price_basis"] != "adjusted-close" or info["exchange_calendar"] != "XNYS" or
            not info["source"] or start.utcoffset() is None or start.date().isoformat() < END):
        raise ValueError("Source, session calendar, basis, or panel fingerprint mismatch")
    with path.open(newline="", encoding="utf-8-sig") as f:
        data = list(csv.DictReader(f))
    dates = [_day(row["date"]) for row in data]
    if dates != sorted(set(dates)) or dates != info["sessions"]:
        raise ValueError("Panel must exactly match the source's complete chronological session list")
    observations = [i for i, d in enumerate(dates) if START <= d <= END]
    first, last = map(date.fromisoformat, (START, END))
    calendar = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)
                if (first + timedelta(days=i)).weekday() < 5]
    calendar = [d for d in calendar if d not in XNYS_CLOSED]
    if not observations or observations[0] < TRAINING or [dates[i] for i in observations] != calendar:
        raise ValueError("The registered formation or test calendar is incomplete")
    window = data[observations[0] - TRAINING:observations[-1] + 1]
    checked = [dict(date=r["date"], **{a: float(r[a]) for a in ASSETS}) for r in window]
    if any(not isfinite(r[a]) or r[a] <= 0 for r in checked for a in ASSETS):
        raise ValueError("Positive finite complete adjusted-close marks required")
    return info, checked


def historical(path, manifest):
    info, observed = load_panel(path, manifest)
    sys.path.insert(0, str(ROOT / "apps" / "engine"))
    import pandas as pd
    from threadpoolctl import threadpool_limits
    from qresearch.regimes import RegimeConfig, regimes

    config = RegimeConfig(initial_train=TRAINING, refit_every=126, seed=42, iterations=200)
    with threadpool_limits(limits=1):
        result = regimes(config, dict(assets=list(ASSETS), currency="USD", synthetic=False), pd.DataFrame(observed))
    dynamic = dict(result["results"]["HMM allocation"], configuration=config.model_dump())
    static = result["baseline_account"]
    dates = {r["date"] for r in dynamic["equity"]}
    marks = {r["date"]: {a: r[a] for a in ASSETS} for r in observed if r["date"] in dates}
    return dict(classification="later-historical-research-not-prospective", method=METHOD, execution=TRADING,
                provenance=dict(panel_sha256=info["sha256"], manifest_sha256=sha256(manifest.read_bytes()).hexdigest(),
                                source=info["source"], captured_at=info["captured_at"]),
                test_start=START, test_end=END, original_static=static["metrics"],
                dynamic=report(net_path(dynamic, marks), config.annualization),
                limitations=["Neither private prior exposure nor original point-in-time adjustments are verified.",
                             "Fixed accepted quantities; savings not reinvested, rejected trades not retried.",
                             "Adjusted-price execution, shorting and internal crossing are hypothetical.",
                             "This tests cost mechanics, not a new signal or a realized/prospective P&L uplift."])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--archive-only", action="store_true")
    modes.add_argument("--panel", type=Path)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args(argv)
    if bool(args.panel) != bool(args.manifest):
        parser.error("--panel and --manifest must be supplied together")
    try:
        out = archive(ROOT / "research/validation/results/daily.csv") if args.archive_only else historical(args.panel, args.manifest)
    except (ValueError, TypeError, KeyError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(out, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
