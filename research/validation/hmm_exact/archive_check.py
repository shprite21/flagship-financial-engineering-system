"""Recheck the published 5-bp daily/21-session HMM and static archive, offline."""
from __future__ import annotations

import argparse
import csv
from datetime import date
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
ARCHIVE = ROOT / "research/performance/results/regime-v1/daily.csv"
ARCHIVE_SHA256 = "6798d9838f75045bc23262d10b4b30d6c771a3c360700cbfae6fd272b7c42e7c"
CELLS = (("original", "static"), ("original", "hmm"), ("monthly", "static"), ("monthly", "hmm"))
LABELS = ("daily_static", "daily_hmm", "fixed_21_sessions_static", "fixed_21_sessions_hmm")
CONTRASTS = {
    "raw_daily_hmm_minus_static": (-1, 1, 0, 0),
    "controlled_21_session_hmm_minus_static": (0, 0, -1, 1),
    "hmm_by_cadence_interaction": (1, -1, -1, 1),
}
SESSION_COUNT = 1_255
FIRST, LAST = "2021-01-04", "2025-12-31"
BLOCK, DRAWS, SEED = 20, 3999, 1729
ANNUAL = 252
TURNOVER_TARGET = 5.0


def matched_cells(rows):
    cells = {key: {} for key in CELLS}
    for row in rows:
        key = row["specification"], row["arm"]
        if row["cost_bps"] != "5" or key not in cells:
            continue
        day = row["date"]
        if date.fromisoformat(day).isoformat() != day or day in cells[key]:
            raise ValueError("Invalid or duplicate archive date")
        r, t = float(row["net_return"]), float(row["turnover"])
        if not (np.isfinite(r) and np.isfinite(t) and r > -1 and t >= 0):
            raise ValueError("Invalid archived net return or turnover")
        cells[key][day] = r, t
    dates = sorted(cells[CELLS[0]])
    if (len(dates) != SESSION_COUNT or dates[0] != FIRST or dates[-1] != LAST
            or any(sorted(cells[key]) != dates for key in CELLS)):
        raise ValueError("Expected four complete return arms on the same 1,255 archived dates")
    values = np.array([[cells[key][day] for key in CELLS] for day in dates], dtype=float)
    return values[:, :, 0], values[:, :, 1]


def load(path=ARCHIVE):
    with path.open("rb") as stream:
        raw = stream.read(9_000_001)
    if sha256(raw).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("Published HMM daily ledger does not match its byte pin")
    return matched_cells(csv.DictReader(StringIO(raw.decode("ascii"), newline="")))


def _sharpe(values):
    volatility = values.std(axis=-2, ddof=1)
    if np.any(volatility <= 1e-12):
        raise ValueError("Undefined Sharpe in registered archive comparison")
    return np.sqrt(ANNUAL) * values.mean(axis=-2) / volatility


def _intervals(returns, weights):
    rng = np.random.default_rng(SEED)
    n = len(returns)
    offsets = np.arange(BLOCK)
    chunks = (n + BLOCK - 1) // BLOCK
    mean, sharpe = [], []
    for start in range(0, DRAWS, 128):
        begins = rng.integers(n, size=(min(128, DRAWS - start), chunks, 1))
        common_dates = ((begins + offsets) % n).reshape(len(begins), -1)[:, :n]
        paired = returns[common_dates]
        mean.append((paired.mean(axis=1) @ weights) * 10_000)
        sharpe.append(_sharpe(paired) @ weights)
    return (np.quantile(np.concatenate(mean), [.025, .975], axis=0).T,
            np.quantile(np.concatenate(sharpe), [.025, .975], axis=0).T)


def analyze():
    returns, turnover = load()
    design = np.asarray(list(CONTRASTS.values()), dtype=float).T
    sh = _sharpe(returns)
    daily_mean = returns.mean(axis=0) * 10_000
    mean_ci, sh_ci = _intervals(returns, design)
    annual_turnover = turnover.mean(axis=0) * ANNUAL
    body = {
        "classification": "prior-inspected-archive-only-5bp-fixed-21-session-cadence",
        "archive_sha256": ARCHIVE_SHA256, "sessions": SESSION_COUNT, "first": FIRST, "last": LAST,
        "cost_bps_per_side": 5, "annualization_sessions": ANNUAL,
        "block_sessions": BLOCK, "draws": DRAWS, "seed": SEED,
        "confidence": "marginal 95% paired circular-block percentile intervals; exploratory and not multiplicity adjusted",
        "turnover_basis": "archived executed absolute reference-close notional / prior NAV × 252",
        "strict_annual_turnover_target_x": TURNOVER_TARGET,
        "cells": {key: {
            "sharpe": float(sh[j]), "mean_net_bp_per_session": float(daily_mean[j]),
            "total_net_return": float(np.prod(1 + returns[:, j]) - 1),
            "annual_turnover_x": float(annual_turnover[j]),
            "meets_strict_turnover_target": bool(annual_turnover[j] < TURNOVER_TARGET),
        } for j, key in enumerate(LABELS)},
        "contrasts": {key: {
            "mean_net_bp_per_session": float((daily_mean @ design)[j]),
            "mean_net_bp_per_session_ci95": mean_ci[j].tolist(),
            "sharpe_difference": float((sh @ design)[j]),
            "sharpe_difference_ci95": sh_ci[j].tolist(),
        } for j, key in enumerate(CONTRASTS)},
        "interaction_definition": "(21-session HMM − 21-session static) − (daily HMM − daily static)",
        "market_price_to_account_replayed": False, "fresh_holdout": False, "deployment_eligible": False,
        "missing": ["exact requested EMA/band/hysteresis control", "same-persistence placebo",
                    "per-asset execution replay", "confirmatory deflated Sharpe"],
    }
    return {"id": sha256(encoded(body)).hexdigest(), "body": body}


def encoded(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--verify", type=Path, help="Compare a previously exported result after rebuilding")
    args = p.parse_args()
    result = analyze()
    if args.verify:
        supplied = args.verify.read_bytes()
        supplied = supplied.removesuffix(b"\r\n") if supplied.endswith(b"\r\n") else supplied.removesuffix(b"\n")
        if supplied != encoded(result):
            p.error("Archived check differs from supplied result")
        print(result["id"])
    else:
        print(encoded(result).decode())


if __name__ == "__main__":
    main()
