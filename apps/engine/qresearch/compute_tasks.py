"""Bounded local CPU dispatch for one registered synthetic research task.

Run from apps/engine: python -m qresearch.compute_tasks {plan,run} --help.
No arbitrary jobs, data sources, subprocess commands or device discovery.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
import hashlib
from importlib.metadata import version
import json
import math
import multiprocessing
import os
from pathlib import Path
import platform
import time

TASK = "synthetic-european-call-mc-v1"
MAX_TRIALS = 32
MAX_SAMPLES = 1_000_000
MAX_PAYOFFS = 8_000_000
MAX_WORKERS = 4
MIB = 1024**2
# The existing plain kernel batches at 100,000 samples. Reserve eight float64
# arrays per sample for its array working set. This is not a process RSS limit.
MAX_KERNEL_BATCH = 100_000
ARRAY_BYTES_PER_SAMPLE = 8 * 8


@dataclass(frozen=True)
class Experiment:
    spot: float = 100.0
    strike: float = 100.0
    maturity_years: float = 0.5
    rate: float = 0.02
    volatility: float = 0.22
    samples: int = 100_000
    trials: int = 4
    seed: int = 42

    def __post_init__(self):
        limits = (
            ("spot", .01, 1e6, False),
            ("strike", .01, 1e6, False),
            ("maturity_years", 0., 5., False),
            ("rate", -.2, 1., False),
            ("volatility", 0., 1., False),
            ("samples", 2, MAX_SAMPLES, True),
            ("trials", 1, MAX_TRIALS, True),
            ("seed", 0, 2**32 - 1, True),
        )
        for name, lo, hi, integer in limits:
            value = getattr(self, name)
            typed = type(value) is int if integer else type(value) in (int, float)
            if not typed or not lo <= value <= hi:
                raise ValueError(f"{name} must be in [{lo}, {hi}]")
            if not integer:
                object.__setattr__(self, name, float(value) + 0.0)
        if self.samples * self.trials > MAX_PAYOFFS:
            raise ValueError(f"total payoff evaluations exceed {MAX_PAYOFFS:,}")
        if self.seed + self.trials > 2**32:
            raise ValueError("last trial seed exceeds uint32")


@dataclass(frozen=True)
class Resources:
    workers: int = 1
    array_budget_mib: int = 32

    def __post_init__(self):
        if type(self.workers) is not int or not 1 <= self.workers <= MAX_WORKERS:
            raise ValueError(f"workers must be an integer in [1, {MAX_WORKERS}]")
        if type(self.array_budget_mib) is not int or not 1 <= self.array_budget_mib <= 256:
            raise ValueError("array budget must be an integer in [1, 256] MiB")


def cpu_limit():
    try:
        return max(1, len(os.sched_getaffinity(0))), "process-affinity"
    except (AttributeError, NotImplementedError, OSError):
        probe = getattr(os, "process_cpu_count", None)
        if probe is not None and (found := probe()):
            return max(1, found), "process-cpu-count"
        return max(1, os.cpu_count() or 1), "host-cpu-count"


def plan(experiment: Experiment, resources: Resources):
    cpus, cpu_source = cpu_limit()
    per_worker = min(experiment.samples, MAX_KERNEL_BATCH) * ARRAY_BYTES_PER_SAMPLE
    budget = resources.array_budget_mib * MIB
    affordable = budget // per_worker
    if not affordable:
        raise ValueError("array budget cannot accommodate one trial; reduce samples or raise budget")
    limits = {
        "requested": resources.workers, "logical_cpus": cpus, "trials": experiment.trials,
        "modeled_arrays": affordable,
    }
    active = min(limits.values())
    return {
        "backend": "cpu", "workers": active, "requested_workers": resources.workers,
        "worker_limits": limits, "cpu_count_source": cpu_source,
        "work_items": experiment.trials,
        "payoffs": experiment.samples * experiment.trials,
        "array_budget_bytes": budget, "modeled_array_bytes_per_worker": per_worker,
        "modeled_peak_array_bytes": per_worker * active,
        "limitations": [
            "Array estimate excludes Python, libraries and process overhead; not an RSS cap.",
            "Logical CPU visibility is not a CPU quota, throughput or GPU measurement.",
        ],
    }


def digest(value):
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def lineage():
    root = Path(__file__).resolve().parent
    names = ("compute_tasks.py", "mc_benchmark.py", "options.py")
    return {
        "sources": {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names},
        "python": platform.python_version(), "numpy": version("numpy"),
        "platform": platform.system(), "machine": platform.machine(),
    }


def trial(item):
    from threadpoolctl import threadpool_limits
    from .mc_benchmark import plain

    experiment, seed = item
    with threadpool_limits(limits=1):
        price, se = plain(experiment, experiment.samples, seed)
    if not all(math.isfinite(value) and value >= 0 for value in (price, se)):
        raise ValueError("non-finite or negative Monte Carlo estimate")
    return {"seed": seed, "value_per_unit": price, "standard_error_per_unit": se}


def _worker_init():
    # Child only, before importing NumPy/SciPy. Bound native-thread oversubscription.
    for name in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS", "BLIS_NUM_THREADS"):
        os.environ[name] = "1"


def run(experiment: Experiment, resources: Resources):
    execution = plan(experiment, resources)
    computation = dict(task=TASK, synthetic=True, experiment=asdict(experiment), runtime=lineage())
    items = [(experiment, experiment.seed + i) for i in range(experiment.trials)]
    started = time.perf_counter()
    if execution["workers"] == 1:
        trials = list(map(trial, items))
    else:
        with ProcessPoolExecutor(
            max_workers=execution["workers"], initializer=_worker_init,
            mp_context=multiprocessing.get_context("spawn"),
        ) as pool:
            trials = list(pool.map(trial, items))
    from .options import values

    reference = values(experiment.spot, experiment.strike, experiment.maturity_years,
                       experiment.rate, experiment.volatility)["price"]
    result = {"analytic_value_per_unit": reference, "trials": trials}
    return {
        **computation, "experiment_id": digest(computation), "execution": execution,
        "result": result, "result_sha256": digest(result),
        "wall_ms": (time.perf_counter() - started) * 1000,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("plan", "run"))
    for name, value in asdict(Experiment()).items():
        parser.add_argument("--" + name.replace("_", "-"), type=type(value), default=value)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--array-budget-mib", type=int, default=32)
    args = vars(parser.parse_args(argv))
    action = args.pop("action")
    try:
        resources = Resources(args.pop("workers"), args.pop("array_budget_mib"))
        experiment = Experiment(**args)
        if action == "run":
            report = run(experiment, resources)
        else:
            report = dict(task=TASK, synthetic=True, experiment=asdict(experiment),
                          execution=plan(experiment, resources))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
