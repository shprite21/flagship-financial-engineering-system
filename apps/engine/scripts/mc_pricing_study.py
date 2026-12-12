"""Compare FES option estimators with the archived plain Monte Carlo study."""
import csv
import hashlib
import json
import math
import platform
import statistics
from collections import defaultdict
from pathlib import Path

import numpy as np

from qresearch import option_methods, options


ROOT = Path(__file__).resolve().parents[3]
LAB = ROOT / "research/labs/cuda-pricing"
ARCHIVE = LAB / "archive/2026-10-29"
SIZES = (10_000, 100_000, 1_000_000, 10_000_000)
SEEDS = range(42, 72)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_archive(reference):
    for manifest in (LAB / "source-hashes.json", ARCHIVE / "sha256.json"):
        for name, expected in json.loads(manifest.read_text()).items():
            if digest(LAB / name) != expected:
                raise ValueError(f"Source or evidence hash mismatch for {name}")
    groups = defaultdict(dict)
    with (ARCHIVE / "benchmark.csv").open(newline="") as source:
        for row in csv.DictReader(source):
            backend, n, seed = row["backend"], int(row["samples"]), int(row["seed"])
            group = groups[backend, n]
            terms = tuple(float(row[k]) for k in ("spot", "strike", "maturity", "rate", "volatility"))
            if terms != (100, 100, 1, .05, .20) or not math.isclose(
                float(row["black_scholes"]), reference, rel_tol=0, abs_tol=1e-12
            ):
                raise ValueError("Archived contract differs from the FES reference")
            if seed in group or int(row["trial"]) != seed - SEEDS.start:
                raise ValueError("Duplicate or inconsistent archived trial")
            group[seed] = row
    if set(groups) != {(backend, n) for backend in ("cpu", "gpu") for n in SIZES}:
        raise ValueError("Unexpected archived workloads")
    if any(set(group) != set(SEEDS) for group in groups.values()):
        raise ValueError("Incomplete archived trials")
    return groups


def rmse(prices, reference):
    return math.sqrt(statistics.mean((price - reference) ** 2 for price in prices))


def study():
    terms = dict(spot=100, strike=100, maturity_years=1, rate=.05, volatility=.20, option_type="call")
    reference = options.values(terms["spot"], terms["strike"], terms["maturity_years"],
                               terms["rate"], terms["volatility"], terms["option_type"])["price"]
    groups = read_archive(reference)
    archived = []
    for n in SIZES:
        cpu, gpu = (list(groups[backend, n].values()) for backend in ("cpu", "gpu"))
        cpu_ms, gpu_ms = (statistics.median(float(row["total_ms"]) for row in rows) for rows in (cpu, gpu))
        archived.append(dict(payoffs=n, cpu_median_ms=cpu_ms, gpu_median_ms=gpu_ms,
                             speedup=cpu_ms / gpu_ms,
                             plain_gpu_rmse=rmse((float(row["price"]) for row in gpu), reference)))

    trials, matched = [], []
    # Only these archived budgets fit the existing MethodsConfig evaluation-pair limit.
    for n in SIZES[:2]:
        evaluation_pairs = n // 2 - 1024
        runs = []
        for seed in SEEDS:
            result = option_methods.monte_carlo(option_methods.MethodsConfig(
                **terms, pairs=evaluation_pairs, seed=seed))
            if 2 * (result["evaluation_pairs"] + result["pilot_pairs"]) != n:
                raise ValueError("FES estimator payoff budget changed")
            runs.append(dict(payoffs=n, seed=seed, **result))
        trials.extend(runs)
        matched.append(dict(payoffs=n, evaluation_pairs=evaluation_pairs,
                            antithetic_rmse=rmse((r["antithetic_price"] for r in runs), reference),
                            control_rmse=rmse((r["control_price"] for r in runs), reference)))
    sources = [Path(__file__).resolve(), Path(options.__file__), Path(option_methods.__file__),
               ARCHIVE / "benchmark.csv", LAB / "source-hashes.json", ARCHIVE / "sha256.json"]
    return dict(contract=terms, analytical_price=reference, seeds=list(SEEDS),
                python=platform.python_version(), numpy=np.__version__,
                sha256={p.relative_to(ROOT).as_posix(): digest(p) for p in sources},
                archived_native=archived, fes_matched_payoffs=matched, fes_trials=trials)


if __name__ == "__main__":
    print(json.dumps(study(), indent=2, allow_nan=False))
