"""Offline multiplicity audit: archived screen arithmetic and truth-known synthetic controls."""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
from itertools import combinations
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "apps/engine"))

import numpy as np
import pandas as pd
from qresearch.basket import BasketConfig, basket
from qresearch.cointegration import spread_targets
from qresearch.equity_account import AccountConfig, simulate_account
from qresearch.research_validation import by_adjust
from qresearch.spread_discovery import ECONOMIC_GROUPS, discover

ARCHIVE = ROOT / "research/performance/results/spreads-v3"
ARCHIVE_HASHES = {
    "trials": "dab16dfff9748a8fe04ec7541533207d8bdf62abc8df44d2c167b9b21220d961",
    "results": "38daa3299bd7f42d96a63450398652c0e528496f1a2b536bd2e638441ffe6d9a",
}
GROUPS = {f"G{i}": [f"G{i}{letter}" for letter in "ABCD"] for i in range(6)}
ASSETS = [a for group in GROUPS.values() for a in group]
ALTERNATIVES = (("G0A", "G0B"), ("G1A", "G1B"))
CASES = ("all_null", "mixed_persistent", "mixed_holdout_break")
SEED = 1729
FORMATION, VALIDATION, HOLDOUT = 378, 126, 126
START = FORMATION + VALIDATION
ALPHA = .05
GROSS = .25
COSTS = {"base": (2, 3, .03), "stress": (4, 6, .06)}


def encoded(body):
    return json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _pair_keys(groups):
    return [(group, *pair) for group, assets in groups.items() for pair in combinations(assets, 2)]


def _fdr(rows, keys):
    if [(row["sector"], *row["assets"]) for row in rows] != keys:
        raise ValueError("Incomplete, duplicate or reordered multiplicity family")
    p = [r["p_value"] for r in rows]
    q = by_adjust(p)
    for row, adjusted in zip(rows, q, strict=True):
        if (not np.isclose(adjusted, row["dependent_fdr_q"], rtol=0, atol=1e-12)
                or row["statistically_eligible"] != bool(adjusted <= ALPHA and row["diagnostics"].get("stable"))):
            raise ValueError("Archived BY/stability gate failed reconciliation")
    return dict(tested=len(rows), nominal=sum(x < ALPHA for x in p),
                stable=sum(bool(r["diagnostics"].get("stable")) for r in rows),
                by=int((q <= ALPHA).sum()), joint=sum(r["statistically_eligible"] for r in rows),
                executable=sum(r["executable_eligible"] for r in rows))


def audit_archive(folder=ARCHIVE):
    trial_bytes = (folder / "trials.json").read_bytes()
    result_bytes = (folder / "results.json").read_bytes()
    hashes = {"trials": sha256(trial_bytes).hexdigest(), "results": sha256(result_bytes).hexdigest()}
    if hashes != ARCHIVE_HASHES:
        raise ValueError("Published spread archives differ from the pinned bytes")
    trials, results = json.loads(trial_bytes), json.loads(result_bytes)
    keys = _pair_keys(ECONOMIC_GROUPS)
    folds = []
    for fold in range(10):
        rows = [r for r in trials if r["fold"] == fold and r["family"] == "dynamic_pairs"]
        if ([r["entry"] for r in rows] != [1.5, 2., 2.5] or
                any(rows[0]["screen"] != r["screen"] or rows[0]["formation_last"] != r["formation_last"]
                    for r in rows[1:])):
            raise ValueError("Archive threshold variants do not share one formation family")
        independent = [r for r in results if r["fold"] == fold and r["family"] == "dynamic_pairs"
                       and r["cost_bps"] == 5]
        if len(independent) != 1:
            raise ValueError("Expected one published 5-bp outer result per fold")
        item = independent[0]
        folds.append(dict(fold=fold, formation_last=rows[0]["formation_last"], **_fdr(rows[0]["screen"], keys),
                          inner_trade_threshold_selected=item["selected_entry"] is not None,
                          outer_rebalances=item["accepted_rebalances"], outer_pnl=item["net_pnl"]))
    return dict(classification="recalculated-published-derived-screen-arithmetic-only",
                source_price_panel_replayed=False, archive_is_fresh_holdout=False,
                archive_sha256=hashes,
                folds=folds, thresholds_per_identical_family=3,
                counts={field: sum(row[field] for row in folds)
                        for field in ("tested", "nominal", "stable", "by", "joint", "executable",
                                      "inner_trade_threshold_selected", "outer_rebalances", "outer_pnl")})


def synthetic(case):
    if case not in CASES:
        raise ValueError("Unknown frozen synthetic scenario")
    n = START + HOLDOUT
    rng = np.random.default_rng(SEED)
    market = np.cumsum(rng.normal(0, .006, n))
    innovations = rng.normal(0, .015, (n, len(ASSETS)))
    levels = np.log(100) + market[:, None] + innovations.cumsum(axis=0)
    for k, (left, right) in enumerate(ALTERNATIVES):
        shocks = rng.normal(0, .012, n)
        if case == "all_null":
            continue
        e = np.zeros(n)
        for t in range(1, n):
            detached = case == "mixed_holdout_break" and k == 1 and t >= START
            e[t] = (1.0 if detached else .86) * e[t - 1] + shocks[t] + (.001 if detached else 0.)
        levels[:, ASSETS.index(left)] = levels[:, ASSETS.index(right)] + e
    fixture_dates = pd.bdate_range("2000-01-03", periods=n).strftime("%Y-%m-%d")
    return pd.DataFrame(np.exp(levels), columns=ASSETS, index=fixture_dates)


def freeze(frame):
    if list(frame.columns) != ASSETS or len(frame) != START + HOLDOUT or (
            not frame.index.is_monotonic_increasing or not frame.index.is_unique):
        raise ValueError("Expected exact fixture group order and chronological sample")
    # Passing only the formation prefix provides a stronger boundary than slicing inside the estimator.
    formation = frame.iloc[:FORMATION]
    rows = discover(formation, formation.index[-1], groups=GROUPS)
    keys = _pair_keys(GROUPS)
    counts = _fdr(rows, keys)
    selected = {}
    for arm, rank_key in (("nominal_plus_stability", "p_value"), ("by_plus_stability", "dependent_fdr_q")):
        eligible = [r for r in rows if r["diagnostics"].get("stable") and
                    (r[rank_key] < ALPHA if arm.startswith("nominal") else r[rank_key] <= ALPHA)]
        winners = {}
        for r in sorted(eligible, key=lambda r: (r[rank_key], r["assets"])):
            winners.setdefault(r["sector"], dict(assets=r["assets"], weights=r["fit"]["weights"]))
        selected[arm] = winners
    selected["cash"] = {}
    return dict(formation_last=formation.index[-1], counts=counts, selected=selected,
                rows=[dict(sector=r["sector"], assets=r["assets"], p=r["p_value"], q=r["dependent_fdr_q"],
                           stable=bool(r["diagnostics"].get("stable")), joint=r["statistically_eligible"],
                           executable=r["executable_eligible"]) for r in rows])


def _metrics(metrics):
    values = {k: None if metrics[k] is None else round(float(metrics[k]), 10)
              for k in ("net_pnl", "total_return", "sharpe")}
    return {**values, **{k: int(metrics[k]) for k in ("accepted_rebalances", "rejected_rebalances")}}


def evaluate(frame, frozen):
    # Test begins at START. START-1 is a decision-only close, never a test return.
    prices = frame[ASSETS].to_numpy()
    values = {}
    for arm, winners in frozen["selected"].items():
        targets = np.zeros((len(frame), 1, len(ASSETS)))
        for selected in winners.values():
            names = selected["assets"]
            indices = [ASSETS.index(name) for name in names]
            sleeve, _ = spread_targets(prices[:, indices], names, selected["weights"], START - 1, len(frame) - 1,
                                       lookback=20, entry=2., exit=.5, exposure=GROSS / len(winners))
            targets[:, :, indices] += sleeve
        values[arm] = {}
        for label, (commission, slippage, borrow) in COSTS.items():
            account = simulate_account(prices, frame.index.tolist(), targets, [arm], ASSETS,
                                       AccountConfig(commission_bps=commission, slippage_bps=slippage,
                                                     annual_borrow_rate=borrow),
                                       START - 1, len(frame) - 1, liquidate=True)
            values[arm][label] = _metrics(account["metrics"])
    return values


def original_nested(frame):
    # A prespecified true fixture pair; do not choose whichever pair performed best.
    pair = list(ALTERNATIVES[0])
    cfg = BasketConfig(method="eg", train_window=START, validation_window=VALIDATION, test_window=HOLDOUT,
                       trials=12, seed=SEED)
    result = basket(cfg, dict(assets=pair, currency="USD", synthetic=True), frame.rename_axis("date").reset_index())
    fold, = result["folds"]
    trials = result["results"]["Basket comparison"]["trials"]
    return dict(scope="original-single-pair-nested-Basket-path-on-fixed-synthetic-pair-not-cross-pair-selection",
                pair=pair, trial_status=dict(Counter(t["status"] for t in trials)), selected=fold["selected"],
                traces=[dict(number=t["number"], status=t["status"], params=t["params"], score=t["value"])
                        for t in trials],
                calibration_last=fold["calibration_last"], validation_last=fold["validation_last"],
                test_first=fold["test_first"], test_last=fold["test_last"],
                accounts={arm: _metrics(run["metrics"]) for arm, run in fold["accounts"].items()})


def _scenario(case):
    frame = synthetic(case)
    frozen = freeze(frame)
    known_at_formation = set() if case == "all_null" else set(ALTERNATIVES)
    known_at_test = known_at_formation - ({ALTERNATIVES[1]} if case == "mixed_holdout_break" else set())
    rows = frozen["rows"]
    # Descriptive counts of these labeled paths, not an estimated statistical error rate.
    selected_pairs = {tuple(r["assets"]) for r in frozen["selected"]["by_plus_stability"].values()}
    truth = dict(formation_alternatives=[list(p) for p in sorted(known_at_formation)],
                 persistent_alternatives=[list(p) for p in sorted(known_at_test)],
                 formation_alternatives_not_selected_by_gate=[list(p) for p in sorted(known_at_formation - selected_pairs)],
                 broken_alternatives_selected_by_gate=[list(p) for p in sorted(selected_pairs & (known_at_formation - known_at_test))],
                 false_nominal=sum(r["p"] < ALPHA and tuple(r["assets"]) not in known_at_formation for r in rows),
                 false_by=sum(r["q"] <= ALPHA and tuple(r["assets"]) not in known_at_formation for r in rows),
                 true_joint=sum(r["joint"] and tuple(r["assets"]) in known_at_formation for r in rows))
    return dict(truth=truth, freeze=frozen, frozen_weights_no_test_refit=True, valuation=evaluate(frame, frozen))


def run():
    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    scenarios = {case: _scenario(case) for case in CASES}
    source_paths = [Path(__file__)] + [ROOT / "apps/engine/qresearch" / (name + ".py") for name in (
        "basket", "cointegration", "equity_account", "research_validation", "spread_discovery")]
    body = dict(classification="published-derived-archive-and-separately-synthetic-controls",
                protocol=dict(seed=SEED, groups=GROUPS, formation=FORMATION, validation=VALIDATION,
                              holdout=HOLDOUT, fdr_alpha=ALPHA, gross_cap_target=GROSS, costs=COSTS),
                versions={name: version(name) for name in ("numpy", "pandas", "scipy", "statsmodels", "optuna", "pydantic")},
                code_sha256={p.relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest() for p in source_paths},
                archive=audit_archive(), synthetic=scenarios, original_nested=original_nested(synthetic("mixed_persistent")),
                market_edge_validated=False, executable_universe_validated=False,
                availability="No authorized point-in-time price, membership and borrow panel supplied")
    return dict(id=sha256(encoded(body)).hexdigest(), body=body)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    artifact = run()
    raw = encoded(artifact)
    if args.verify:
        from evidence.json_cli import remove_record_terminator
        if remove_record_terminator(args.verify.read_bytes()) != raw:
            parser.error("Reconstructed audit differs from supplied evidence")
        print(artifact["id"])
    else:
        print(raw.decode())


if __name__ == "__main__":
    main()
