"""Bounded, immutable synthetic strategy campaigns, using the FES pipeline.

From apps/engine:
  python -m research.strategy_factory --profile NEW_DIR plan --preset throughput
  python -m research.strategy_factory --profile NEW_DIR run CAMPAIGN_ID --limit 8
"""
from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import replace
from functools import lru_cache
from importlib.metadata import version
from itertools import groupby, product
import json
import math
from multiprocessing import get_context
from pathlib import Path
import platform
import re
import sqlite3
from time import monotonic
from typing import Annotated, Literal

from pydantic import Field, field_validator

from backtesting import VectorizedBacktester
from data.research_source import make_demo_bundle
from evidence.storage import Store, canonical, digest
from research.projects.service import encode_bundle
from research.workspace import (
    CATALOG, ResearchRequest, StrictModel, clean_json, pipeline_for,
    research_metrics, research_source_hash, subset_bundle,
)

CAMPAIGN = "strategy_factory_campaign_v1"
TRIAL = "strategy_factory_trial_v1"
MAX_CANDIDATES = 1024
MAX_WORKERS = 6
DEVELOPMENT = 720
WARMUP = 252
TICKERS = ("AAPL", "MSFT", "AMZN", "GOOGL", "META", "JPM", "XOM", "UNH")
Lookback = Annotated[int, Field(strict=True, ge=5, le=250)]
Cadence = Literal["daily", "weekly", "monthly"]
Regime = Annotated[bool, Field(strict=True)]


class Grid(StrictModel):
    """The DSL describes known configurations, never executable code or provider settings."""
    strategies: tuple[str, ...] = Field(default=tuple(CATALOG), min_length=1, max_length=8)
    lookbacks: tuple[Lookback, ...] = Field(default=(20, 63, 126), min_length=1, max_length=32)
    rebalances: tuple[Cadence, ...] = Field(default=("weekly",), min_length=1, max_length=3)
    regimes: tuple[Regime, ...] = Field(default=(False,), min_length=1, max_length=2)
    commission_bps: int = Field(default=2, strict=True, ge=1, le=50)
    slippage_bps: int = Field(default=3, strict=True, ge=1, le=50)

    @field_validator("strategies")
    @classmethod
    def catalogue_only(cls, values):
        if set(values) - set(CATALOG):
            raise ValueError("Use an available FES catalogue strategy identifier")
        return values


def preset(name):
    if name == "throughput":
        # 8 x 21 x 2 x 3 = 1008, no repeats. This registers workloads, not winners.
        return Grid(lookbacks=tuple(range(10, 115, 5)), regimes=(False, True),
                    rebalances=("daily", "weekly", "monthly"))
    if name != "starter":
        raise ValueError("Unknown factory preset")
    return Grid()


def generate(grid):
    incoming = grid.model_dump()
    axes = [tuple(sorted(set(incoming[k]))) for k in ("strategies", "lookbacks", "regimes", "rebalances")]
    expected = math.prod(map(len, axes))
    supplied = math.prod(len(incoming[k]) for k in ("strategies", "lookbacks", "regimes", "rebalances"))
    if expected > MAX_CANDIDATES:
        raise ValueError("Grid exceeds 1024 unique candidates; reduce an axis")
    normalized = Grid.model_validate({
        **incoming, **dict(zip(("strategies", "lookbacks", "regimes", "rebalances"), axes, strict=True)),
    })
    candidates = []
    for strategy, lookback, regime, cadence in product(*axes):
        row = dict(strategy=strategy, lookback=lookback, regime_enabled=regime, rebalance=cadence,
                   commission_bps=grid.commission_bps, slippage_bps=grid.slippage_bps)
        candidates.append({"id": digest({"schema": 1, "candidate": row}), **row})
    return normalized, candidates, supplied-expected


def development():
    bundle = make_demo_bundle()
    index = bundle.close().index
    if len(index) != 900 or tuple(bundle.ohlcv) != TICKERS or tuple(bundle.close()) != TICKERS:
        raise ValueError("Synthetic demo fixture changed")
    # Do not calculate features or study metrics on any reserved observation.
    return subset_bundle(bundle, index[:DEVELOPMENT])


def identity():
    return {
        "engine": research_source_hash(),
        "python": platform.python_version(),
        "libraries": {name: version(name) for name in ("numpy", "pandas", "scipy", "pydantic")},
    }


def plan(grid):
    normalized, candidates, duplicates = generate(grid)
    bundle = development()
    data = encode_bundle(bundle)
    index = bundle.close().index
    body = {
        "schema": 1, "classification": "synthetic-development-screen-only",
        "execution": "disabled", "promotion": "not_authorized",
        "spec": normalized.model_dump(mode="json"), "source": identity(),
        "dataset": dict(source="FES demo seed 7", hash=data["dataset_hash"], observations=len(index),
                        score_start=index[WARMUP].date().isoformat(), through=index[-1].date().isoformat(),
                        excluded_reserved_observations=900-DEVELOPMENT, warmup=WARMUP),
        "execution_assumptions": dict(lag_sessions=1, long_only=True, stress_cost_multiplier=2),
        "candidates": candidates,
    }
    return bundle, body, duplicates


def register(store, grid):
    start = monotonic()
    _, body, duplicates = plan(grid)
    key = store.put(CAMPAIGN, body)
    return {"campaign": key, "generated": len(body["candidates"])+duplicates,
            "registered": len(body["candidates"]), "deduplicated": duplicates,
            "registration_seconds": round(monotonic()-start, 6)}


def mandate(row):
    strategy = row["strategy"]
    return ResearchRequest(
        name="Synthetic factory: " + CATALOG[strategy][1],
        hypothesis="A bounded synthetic development test of the documented catalogue strategy.",
        symbols=list(TICKERS), sleeves=[dict(strategy=strategy, budget=100, lookback=row["lookback"])],
        data_mode="demo", long_only=True, rebalance=row["rebalance"], regime_enabled=row["regime_enabled"],
        train_window=WARMUP, commission_bps=row["commission_bps"], slippage_bps=row["slippage_bps"],
    )


def measures(out):
    # Warmup transactions initialize positions, but are not in the reported scored sample.
    net = out.returns.iloc[WARMUP:]
    return clean_json({
        "observations": len(net), "net_metrics": research_metrics(net),
        "commission_and_borrow_return_drag_sum": out.costs.iloc[WARMUP:].sum(),
        "slippage_return_drag_sum": out.slippage.iloc[WARMUP:].sum(),
        "turnover_sum": out.turnover.iloc[WARMUP:].sum(),
        "turnover_sessions": int((out.turnover.iloc[WARMUP:] > 0).sum()),
        "daily_net_returns_hash": digest(net.to_csv(float_format="%.17g").encode()),
    })


def evaluator(bundle):
    # Rebalance cadence affects execution, not this existing pipeline's pre-trade decisions.
    @lru_cache(maxsize=4)
    def targets(strategy, lookback, regime):
        seed_row = dict(strategy=strategy, lookback=lookback, regime_enabled=regime, rebalance="weekly",
                        commission_bps=2, slippage_bps=3)
        return pipeline_for(mandate(seed_row)).decide(bundle).weights

    prices = bundle.close()

    def evaluate(row):
        config = pipeline_for(mandate(row)).backtest_config
        weights = targets(row["strategy"], row["lookback"], row["regime_enabled"])
        base = VectorizedBacktester(config).run(prices, weights)
        stressed = replace(config, transaction_cost_bps=2*config.transaction_cost_bps,
                           slippage_bps=2*config.slippage_bps)
        adverse = VectorizedBacktester(stressed).run(prices, weights)
        return {"base": measures(base), "double_cost": measures(adverse)}

    return evaluate


def candidate_results(store, key, body):
    valid = {r["id"] for r in body["candidates"]}
    results = {}
    for row in store.list(TRIAL):
        if row["campaign"] != key:
            continue
        saved = store.get(row["id"], TRIAL)
        target = saved["candidate"]
        if target not in valid or target in results or saved["status"] not in ("completed", "failed"):
            raise ValueError("Unexpected or conflicting factory trial evidence")
        results[target] = {"id": row["id"], **saved}
    return results


def scored_paths(row):
    metrics = row["metrics"]
    return metrics["base"]["daily_net_returns_hash"], metrics["double_cost"]["daily_net_returns_hash"]


def distinct_counts(results):
    hashes = [scored_paths(row) for row in results.values() if row["status"] == "completed"]
    return {
        "distinct_base_paths": len({pair[0] for pair in hashes}),
        "distinct_double_cost_paths": len({pair[1] for pair in hashes}),
        "distinct_paired_paths": len(set(hashes)),
        "duplicate_paired_paths": len(hashes)-len(set(hashes)),
    }


def leaderboard(store, key, limit=20):
    """Screen by doubled-cost net return; exact path duplicates count as one entry."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Leaderboard limit must be 1–100")
    body = store.get(key, CAMPAIGN)
    results = candidate_results(store, key, body)
    by_id = {r["id"]: r for r in body["candidates"]}
    groups = {}
    excluded = dict(no_turnover=0, nonfinite_score=0)
    for candidate, row in sorted(results.items()):
        if row["status"] != "completed":
            continue
        base, stress = (row["metrics"][cost] for cost in ("base", "double_cost"))
        if not base["turnover_sessions"] or not stress["turnover_sessions"]:
            excluded["no_turnover"] += 1
            continue
        values = [m["net_metrics"].get("total_return") for m in (base, stress)]
        if any(v is None or not math.isfinite(v) for v in values):
            excluded["nonfinite_score"] += 1
            continue
        hashes = scored_paths(row)
        if hashes in groups:
            prior = groups[hashes]
            if (prior["base_net_return"], prior["double_cost_net_return"]) != tuple(values):
                raise ValueError("Candidates with identical scored paths have conflicting performance")
            prior["equivalent_candidate_ids"].append(candidate)
            continue
        groups[hashes] = dict(
            candidate=by_id[candidate], trial_id=row["id"], equivalent_candidate_ids=[candidate],
            base_net_return=values[0], double_cost_net_return=values[1],
            double_cost_max_drawdown=stress["net_metrics"].get("max_drawdown"),
            base_turnover=base["turnover_sum"], observations=stress["observations"],
        )
    ranked = sorted(groups.values(), key=lambda g: (
        -g["double_cost_net_return"], -g["base_net_return"], g["candidate"]["id"]
    ))
    return {
        "campaign": key, "classification": "descriptive-synthetic-development-leaderboard",
        "execution": "disabled", "promotion": "not_authorized", "validated_alpha": False,
        "registered": len(by_id), "terminal": len(results), "partial": len(results) < len(by_id),
        "distinct_eligible_paths": len(ranked), "excluded": excluded,
        "rows": [dict(rank=i, **row) for i, row in enumerate(ranked[:limit], 1)],
    }


@contextmanager
def profile_runner(store):
    """Prevent concurrent mutations from this CLI without leaving stale pidfiles."""
    connection = sqlite3.connect(store.root / "factory-runner.sqlite", timeout=0)
    try:
        try:
            connection.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise ValueError("A factory runner already owns this profile") from None
            raise
        try:
            yield
        finally:
            connection.rollback()
    finally:
        connection.close()

def trial_entry(evaluate, key, row):
    entry = dict(campaign=key, candidate=row["id"], status="completed")
    try:
        entry["metrics"] = evaluate(row)
    except (ValueError, ArithmeticError) as error:
        entry.update(status="failed", failure=type(error).__name__)
    return entry


_WORKER_EVAL = None
_WORKER_THREADS = None


def _initialize_worker(bundle):
    from threadpoolctl import threadpool_limits

    global _WORKER_EVAL, _WORKER_THREADS
    _WORKER_THREADS = threadpool_limits(limits=1)
    _WORKER_EVAL = evaluator(bundle)


def _evaluate_group(key, candidate_rows):
    return [trial_entry(_WORKER_EVAL, key, row) for row in candidate_rows]


def _parallel(store, key, bundle, rows, workers, cap, boundary):
    """Submit one small decision group per worker. Persist all receipts in the owner."""
    def signal_key(row):
        return row["strategy"], row["lookback"], row["regime_enabled"]

    queue = iter(tuple(group) for _, group in groupby(rows[:cap], key=signal_key))
    pending, completed = set(), []
    admitted = 0
    stop = None
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=get_context("spawn"),
        initializer=_initialize_worker, initargs=(bundle,),
    ) as pool:
        while pending or stop is None:
            while stop is None and len(pending) < workers:
                stop = boundary(admitted)
                if stop:
                    break
                batch = next(queue, None)
                if batch is None:
                    stop = "exhausted"
                    break
                pending.add(pool.submit(_evaluate_group, key, batch))
                admitted += len(batch)
            if not pending:
                break
            done, pending = wait(pending, timeout=.1, return_when=FIRST_COMPLETED)
            for future in done:
                for entry in future.result():
                    store.put(TRIAL, entry)
                    completed.append(entry["status"] == "completed")
    return completed, stop


def status(store, key, *, include_results=False):
    body = store.get(key, CAMPAIGN)
    completed = candidate_results(store, key, body)
    count = sum(row["status"] == "completed" for row in completed.values())
    return {
        "campaign": key, "registered": len(body["candidates"]), "completed": count,
        "failed": len(completed)-count, "remaining": len(body["candidates"])-len(completed),
        **distinct_counts(completed),
        "classification": body["classification"], "execution": body["execution"],
        "promotion": body["promotion"],
        **({"plan": body, "results": [
            completed[row["id"]] for row in body["candidates"] if row["id"] in completed
        ]} if include_results else {}),
    }


def run(store, key, limit=16, seconds=600., cancelled=lambda: False, *, workers=1):
    if (type(limit) is not int or not 1 <= limit <= MAX_CANDIDATES or
            not math.isfinite(seconds) or not 0 < seconds <= 600):
        raise ValueError("Use 1–1024 trials and a scheduling budget in (0, 600] seconds")
    if type(workers) is not int or not 1 <= workers <= MAX_WORKERS:
        raise ValueError("Use 1–6 workers")
    began = monotonic()
    with profile_runner(store):
        saved = store.get(key, CAMPAIGN)
        bundle, body, _ = plan(Grid.model_validate(saved["spec"]))
        if canonical(saved) != canonical(body):
            raise ValueError("Campaign data, engine or runtime changed; register a new campaign")
        existing = candidate_results(store, key, body)
        rows = [row for row in body["candidates"] if row["id"] not in existing]
        cap = min(len(rows), limit)

        def boundary(admitted):
            if admitted >= cap:
                return "exhausted" if admitted == len(rows) else "trial_limit"
            if cancelled():
                return "cancelled"
            if monotonic()-began >= seconds:
                return "time_budget"
            return None

        stop = boundary(0)
        if stop:
            completed = []
        elif workers > 1:
            completed, stop = _parallel(store, key, bundle, rows, workers, cap, boundary)
        else:
            completed = []
            evaluate = evaluator(bundle)
            for row in rows:
                stop = boundary(len(completed))
                if stop:
                    break
                entry = trial_entry(evaluate, key, row)
                store.put(TRIAL, entry)
                completed.append(entry["status"] == "completed")
            stop = stop or boundary(len(completed))
        summary = status(store, key)
    spent = monotonic()-began
    finished = sum(completed)
    return {
        **summary, "computed_now": finished, "attempts_now": len(completed), "workers": workers,
        "elapsed_seconds": round(spent, 6),
        "completed_per_minute_this_run": round(finished*60/spent, 3),
        "stop": stop,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True, help="An isolated, caller-selected local store")
    sub = parser.add_subparsers(dest="action", required=True)
    planning = sub.add_parser("plan")
    choices = planning.add_mutually_exclusive_group()
    choices.add_argument("--preset", choices=["starter", "throughput"])
    choices.add_argument("--grid", type=Path)
    for action in ("run", "status", "leaderboard"):
        command = sub.add_parser(action)
        command.add_argument("campaign")
        if action == "run":
            command.add_argument("--limit", type=int, default=16)
            command.add_argument("--seconds", type=float, default=600.)
            command.add_argument("--workers", type=int, default=1)
        elif action == "leaderboard":
            command.add_argument("--limit", type=int, default=20)
        else:
            command.add_argument("--export", action="store_true")
    args = parser.parse_args()
    if args.action != "plan" and not re.fullmatch("[0-9a-f]{64}", args.campaign):
        parser.error("Invalid campaign identifier")
    store = Store(args.profile)
    try:
        if args.action == "plan":
            if args.grid:
                with args.grid.open("rb") as file:
                    raw = file.read(16_385)
                if len(raw) > 16_384:
                    raise ValueError("Grid file is larger than 16 KiB")
                grid = Grid.model_validate_json(raw)
            else:
                grid = preset(args.preset or "starter")
            result = register(store, grid)
        elif args.action == "run":
            result = run(store, args.campaign, args.limit, args.seconds, workers=args.workers)
        elif args.action == "leaderboard":
            result = leaderboard(store, args.campaign, args.limit)
        else:
            result = status(store, args.campaign, include_results=args.export)
    except KeyboardInterrupt:
        print("Stopped; completed trials are retained. Resume with the same campaign.", flush=True)
        return 130
    except (OSError, ValueError) as error:
        parser.exit(2, f"Strategy factory: {error}\n")
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
