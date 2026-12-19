"""Prospective cointegration challenger. Local files only; never places orders."""
import argparse
import csv
from datetime import date
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import sys

import numpy as np
import optuna

ROOT = Path(__file__).resolve().parents[3]
ENGINE = ROOT / "apps" / "engine"
sys.path.insert(0, str(ENGINE))
from qresearch.cointegration import estimate, spread_targets
from qresearch.equity_account import AccountConfig, simulate_account
from qresearch.spread_discovery import ou_diagnostics

PAIRS = (("GOOGL", "GOOG"), ("FOXA", "FOX"), ("NWSA", "NWS"))
ASSETS = tuple(name for pair in PAIRS for name in pair)
MIN_ANCHOR = "2026-12-18"
FORMATION, VALIDATION, TRIALS, MIN_COMPLETED = 378, 126, 24, 4
ALPHA = .05
STUDY = "same-issuer-share-class-cointegration-v1"
BASELINE = {"lookback": 20, "entry": 2.0, "exit": 0.5}
GROSS = .25
HEDGE_REASONS = ("eg_holm_gate", "unstable_formation_spread", "hedge_not_offsetting")
COSTS = {
    "base": dict(commission_bps=2, slippage_bps=3, annual_borrow_rate=.03),
    "adverse": dict(commission_bps=4, slippage_bps=6, annual_borrow_rate=.06),
}


def digest(raw):
    return sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def identity():
    source = [Path(__file__), ENGINE / "requirements.lock.txt"]
    source += [ENGINE / "qresearch" / name for name in (
        "cointegration.py", "equity_account.py", "spread_discovery.py",
        "origins/arbitrage/signals.py", "origins/arbitrage/spread_builder.py",
    )]
    return {
        "python": platform.python_version(),
        "libraries": {name: version(name) for name in (
            "numpy", "scipy", "pandas", "statsmodels", "pydantic", "optuna",
        )},
        "files": {str(p.relative_to(ROOT)): digest(p.read_bytes()) for p in source},
    }


def session(value):
    return isinstance(value, str) and date.fromisoformat(value).isoformat() == value


def chronology(dates):
    if not dates or not all(session(d) for d in dates) or any(a >= b for a, b in zip(dates, dates[1:])):
        raise ValueError("Need unique, strictly increasing ISO exchange session dates")
    if any(date.fromisoformat(d).weekday() >= 5 for d in dates):
        raise ValueError("A Nasdaq regular trading session cannot be a weekend")


def read_panel(file):
    raw = file.read_bytes()
    rows = csv.reader(raw.decode("utf-8").splitlines())
    if next(rows, []) != ["date", *ASSETS]:
        raise ValueError("Price columns must be exactly date followed by the frozen universe")
    prices, dates = [], []
    for row in rows:
        if len(row) != 1 + len(ASSETS):
            raise ValueError("Incomplete common session; do not forward fill")
        dates.append(row[0])
        prices.append([float(v) for v in row[1:]])
    chronology(dates)
    prices = np.asarray(prices, dtype=float)
    if not np.isfinite(prices).all() or (prices <= 0).any():
        raise ValueError("Need finite positive session prices for every class")
    return dates, prices, digest(raw)


def holm(p):
    if not p or not all(np.isfinite(x) and 0 <= x <= 1 for x in p):
        raise ValueError("Invalid p-value family")
    adjusted = [0.0] * len(p)
    prior = 0.0
    for rank, i in enumerate(sorted(range(len(p)), key=p.__getitem__)):
        prior = min(1.0, max(prior, (len(p) - rank) * p[i]))
        adjusted[i] = prior
    return adjusted


def screen(calibration):
    rows = []
    for j, pair in enumerate(PAIRS):
        pair_prices = calibration[:, 2*j:2*j+2]
        fit, stability = {}, {}
        try:
            fit = estimate(pair_prices, "eg")
            if fit.get("weights") is not None:
                stability = ou_diagnostics(np.log(pair_prices) @ fit["weights"])
        except (ValueError, np.linalg.LinAlgError):
            pass
        # Degenerate fits retain a slot even if no p-value could be estimated.
        p = fit.get("p_value")
        rows.append({
            "pair": list(pair), "fit": fit, "stability": stability,
            "p": 1.0 if p is None else p,
        })
    for row, adj in zip(rows, holm([r["p"] for r in rows]), strict=True):
        weights = row["fit"].get("weights") or [0, 0]
        passes = [
            row["fit"].get("eligible") and adj <= ALPHA,
            row["stability"].get("stable"),
            weights[0] > 0 > weights[1] and abs(sum(weights)) <= .20,
        ]
        row["p_holm"] = adj
        row["rejected"] = [reason for reason, passed in zip(HEDGE_REASONS, passes) if not passed]
    return rows


def account(prices, dates, pair, start, weights, params, costs):
    config = AccountConfig(**costs)
    targets, _ = spread_targets(prices, list(pair), weights, start, len(dates)-1, **params, exposure=GROSS)
    # Stage target units only at changes in spread state. Do not rebalance an open
    # pair for tiny changes in account value or reissue a rejected next-close order.
    mask = np.any(np.diff(targets[:, 0, :], axis=0, prepend=np.zeros((1, 2))) != 0, axis=1)
    result = simulate_account(
        prices, dates, targets, ["spread"], list(pair), config,
        start, len(dates)-1, liquidate=True, decision_mask=mask,
    )
    active = [any(r["positions"].values()) for r in result["equity"]]
    completed = sum(a and not b for a, b in zip(active, active[1:]))
    result["metrics"]["completed_episodes"] = completed
    result["metrics"]["flat_at_end"] = not active[-1]
    return result


def select(prices, dates):
    if len(dates) != FORMATION + VALIDATION:
        raise ValueError("Selection requires 378 formation + 126 inner validation sessions")
    rows = screen(prices[:FORMATION])
    candidates = []
    for j, row in enumerate(rows):
        record = row["trials"] = []
        if row["rejected"]:
            continue
        x = prices[:, 2*j:2*j+2]
        weights = row["fit"]["weights"]
        study = optuna.create_study(
            direction="maximize",
            sampler=optuna.samplers.TPESampler(seed=291 + j, n_startup_trials=8),
        )
        study.enqueue_trial(BASELINE)
        def objective(trial):
            params = dict(
                lookback=trial.suggest_int("lookback", 15, 60, step=5),
                entry=trial.suggest_float("entry", 1.5, 3.0, step=.25),
                exit=trial.suggest_float("exit", .25, .75, step=.25),
            )
            measured = {label: account(x, dates, row["pair"], FORMATION-1, weights, params, costs)["metrics"]
                        for label, costs in COSTS.items()}
            admissible = all(
                m["total_return"] > 0 and m["completed_episodes"] >= MIN_COMPLETED and
                not m["insolvent"] and m["flat_at_end"]
                for m in measured.values()
            )
            score = min(m["total_return"] for m in measured.values())
            item = dict(number=trial.number, params=params, validation=measured, selected_score=score if admissible else None)
            record.append(item)
            if not admissible:
                item["rejected"] = "nonpositive validation return, too few completed episodes, or unresolved account"
                raise optuna.TrialPruned()
            candidates.append((score, j, trial.number, params, weights))
            return score
        study.optimize(objective, n_trials=TRIALS, n_jobs=1)
        if not any(t["selected_score"] is not None for t in record):
            row["rejected"].append("no_robust_net_positive_validation_trial")
    if not candidates:
        return None, rows
    score, j, trial, params, weights = max(candidates, key=lambda c: (c[0], -c[1], -c[2]))
    return dict(pair=list(PAIRS[j]), trial=trial, params=params, weights=weights,
                selection_score=score), rows


def freeze(panel, calendar, source, classification):
    dates, prices, panel_hash = read_panel(panel)
    if dates[-1] < MIN_ANCHOR:
        raise ValueError("Development anchor predates this prospective protocol")
    future = json.loads(calendar.read_bytes())
    if not isinstance(future, list):
        raise ValueError("Calendar must be a JSON list of registered future Nasdaq sessions")
    chronology(future)
    if not 60 <= len(future) <= 126 or future[0] <= dates[-1]:
        raise ValueError("Register 60–126 strictly post-development Nasdaq sessions")
    if classification not in {"synthetic", "authorized-price-proxy"} or not source.strip():
        raise ValueError("Identify locally authorized price data, its basis and calendar provenance")
    selected, rows = select(prices, dates)
    return dict(study=STUDY, source=source, classification=classification, frozen_engine=identity(), development_sha256=panel_hash,
                development_first=dates[0], development_last=dates[-1], sessions=future,
                execution="research_only", candidate=selected, screens=rows)


def block_interval(values):
    if len(values) < 60 or np.std(values) <= 1e-12:
        return None
    rng = np.random.default_rng(9274)
    n, length = len(values), 5
    starts = rng.integers(n, size=(3999, (n + length - 1)//length))
    blocks = (starts[:, :, None] + np.arange(length)) % n
    averages = values[blocks.reshape(len(starts), -1)[:, :n]].mean(axis=1)
    return np.quantile(averages, [.025, .975]).tolist()


def score(frozen, registered_hash, development, holdout):
    raw = frozen.read_bytes()
    if digest(raw) != registered_hash:
        raise ValueError("Freeze does not match the independently registered digest")
    artifact = json.loads(raw)
    if artifact["study"] != STUDY or artifact["frozen_engine"] != identity():
        raise ValueError("Use the exact registered study sources and runtime")
    dated, history, development_sha = read_panel(development)
    dates, future, holdout_sha = read_panel(holdout)
    if artifact["development_sha256"] != development_sha:
        raise ValueError("Development input differs from the freeze")
    if dates != artifact["sessions"] or dates[0] <= dated[-1]:
        raise ValueError("Include exactly the complete, nonoverlapping registered holdout session list")
    item = artifact["candidate"]
    out = dict(study=STUDY, classification=artifact["classification"], execution="research_only",
               holdout_sha256=holdout_sha,
               freeze_sha256=registered_hash, holdout_first=dates[0], holdout_last=dates[-1],
               candidate=item, rejected=[r for r in artifact["screens"] if r["rejected"]],
               status="cash: no eligible candidate", cash_return=0.0, comparisons={})
    if item is None:
        out.update(candidate_net_return=0.0, trades=0)
        return out
    idx = [ASSETS.index(a) for a in item["pair"]]
    whole = np.concatenate((history[:, idx], future[:, idx]))
    start = len(dated)-1
    for name, costs in COSTS.items():
        optimized = account(whole, dated+dates, item["pair"], start, item["weights"], item["params"], costs)
        fixed = account(whole, dated+dates, item["pair"], start, item["weights"], BASELINE, costs)
        daily = []
        for result in (optimized, fixed):
            equity = np.asarray([r["equity"] for r in result["equity"]])
            daily.append(np.diff(equity)/equity[:-1] if np.min(equity) > 0 else None)
        out["comparisons"][name] = dict(
            optimized=optimized,
            fixed=fixed,
            mean_daily_optimized_minus_cash_ci95=block_interval(daily[0]) if daily[0] is not None else None,
            mean_daily_optimized_minus_fixed_ci95=block_interval(daily[0]-daily[1]) if all(x is not None for x in daily) else None,
        )
    base = out["comparisons"]["base"]["optimized"]["metrics"]
    out["candidate_net_return"] = base["total_return"]
    out["status"] = "scored: modeled net outcomes; inspect cash and fixed-policy comparisons"
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    stages = parser.add_subparsers(dest="stage", required=True)
    train = stages.add_parser("freeze")
    train.add_argument("--development", required=True, type=Path)
    train.add_argument("--calendar", required=True, type=Path)
    train.add_argument("--source", required=True)
    train.add_argument("--classification", required=True, choices=("synthetic", "authorized-price-proxy"))
    train.add_argument("--output", required=True, type=Path)
    test = stages.add_parser("score")
    test.add_argument("--freeze", required=True, type=Path)
    test.add_argument("--registered-digest", required=True)
    test.add_argument("--development", required=True, type=Path)
    test.add_argument("--holdout", required=True, type=Path)
    test.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    if args.stage == "freeze":
        document = freeze(args.development, args.calendar, args.source, args.classification)
    else:
        document = score(args.freeze, args.registered_digest, args.development, args.holdout)
    raw = encoded(document)
    with args.output.open("xb") as stream:
        stream.write(raw)
    print(json.dumps(dict(study=STUDY, stage=args.stage, sha256=digest(raw),
                          outcome=("pending_not_observed" if args.stage == "freeze" else document["status"]))))


if __name__ == "__main__":
    main()
