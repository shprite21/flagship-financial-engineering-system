"""Measure European call sampling error and pricing time at fixed payoff budgets."""
from collections import defaultdict
import csv
import math
import os
from pathlib import Path
import platform
import re
import statistics
import tempfile
import time
from typing import Annotated, Literal
import json

import numpy as np
from pydantic import Field, model_validator

from qmodules.economy import process
from . import mc_worker
from .option_methods import MethodsConfig, monte_carlo
from .options import EuropeanTerms, values


class MCBenchmarkConfig(EuropeanTerms):
    backend: Literal["numpy", "cpu", "cuda", "both"] = "numpy"
    budgets: list[Annotated[int, Field(strict=True, ge=2, le=10_000_000)]] = Field(
        default_factory=lambda: [10_000, 100_000], min_length=1, max_length=4)
    repeats: int = Field(5, strict=True, ge=2, le=30)
    seed: int = Field(42, strict=True, ge=0, le=2**32-1)
    target_rmse: float = Field(.01, gt=0)

    @model_validator(mode="after")
    def bound_work(self):
        if self.budgets != sorted(set(self.budgets)):
            raise ValueError("Payoff budgets must be distinct and increasing")
        if self.seed + self.repeats - 1 >= 2**32:
            raise ValueError("Final trial seed exceeds the supported range")
        native_count = {"numpy": 0, "cpu": 1, "cuda": 1, "both": 2}[self.backend]
        total = sum(n * (1 + native_count + int(control_available(self, n))) for n in self.budgets)
        if total * self.repeats + (2 + native_count) * 10_000 > 100_000_000:
            raise ValueError("Reduce budgets or repeats to stay within 100 million payoff evaluations")
        return self


def control_available(c, n):
    return (0 < c.maturity_years <= 5 and 0 < c.volatility <= 1
            and n % 2 == 0 and 256 <= n // 2 - 1024 <= 100_000)


def elapsed_ms(start):
    return (time.perf_counter() - start) * 1000


def plain(c, n, seed):
    rng = np.random.default_rng(seed)
    drift = (c.rate - .5 * c.volatility**2) * c.maturity_years
    width = c.volatility * math.sqrt(c.maturity_years)
    discount = math.exp(-c.rate * c.maturity_years)
    mean = m2 = 0.
    count = 0
    while count < n:
        k = min(n - count, 100_000)
        terminal = c.spot * np.exp(drift + width * rng.standard_normal(k))
        payoff = discount * np.maximum(terminal - c.strike, 0)
        batch_mean = float(payoff.mean())
        delta = batch_mean - mean
        m2 += float(payoff.var()) * k + delta**2 * count * k / (count + k)
        mean += delta * k / (count + k)
        count += k
    return mean, math.sqrt(m2 / (n - 1) / n)


def native_rows(c, reference, cancel, expected_build=None):
    root = mc_worker.INSTALL
    pointer = root / "active"
    if expected_build is None:
        if not pointer.is_file():
            raise ValueError("Native worker unavailable. Build the FES pricing worker or select NumPy.")
        name = pointer.read_text().strip()
    else:
        name = next((p.name for p in sorted(root.glob("worker-*")) if (p / "build.json").is_file()
                     and json.loads((p / "build.json").read_text()) == expected_build), "")
        if not name:
            raise ValueError("Restore the recorded native build to replay this benchmark")
    if not re.fullmatch(r"worker-[a-zA-Z0-9_-]+", name):
        raise ValueError("Invalid native build identifier")
    binary = root / name / "mc_benchmark"
    build = json.loads((binary.parent / "build.json").read_text())
    if build["source_sha256"] != mc_worker.source_identity() or build["binary_sha256"] != mc_worker.sha(binary):
        raise ValueError("Native build fingerprints differ. Rebuild the FES pricing worker.")
    if c.backend != "cpu" and not build["cuda"]:
        raise ValueError("CUDA unavailable in this CPU-only build. Select CPU or build with CUDA.")
    cli_backend = "gpu" if c.backend == "cuda" else c.backend
    with tempfile.TemporaryDirectory(dir=root, prefix="job-") as folder:
        directory = Path(folder)
        command = ["python3", "apps/engine/qresearch/mc_worker.py", "run", name, directory.name,
                   "--backend", cli_backend, "--samples", ",".join(map(str, c.budgets)), "--csv", "trials.csv",
                   "--seed", str(c.seed), "--repeats", str(c.repeats), "--spot", str(c.spot),
                   "--strike", str(c.strike), "--volatility", str(c.volatility), "--rate", str(c.rate),
                   "--maturity", str(c.maturity_years)]
        if os.name == "nt":
            command = ["wsl.exe", "-d", "Ubuntu-24.04", "--cd", str(mc_worker.ROOT), "--exec", *command]
        started = time.perf_counter()
        try:
            log = process(command, mc_worker.ROOT, cancel, 90)
        except InterruptedError:
            raise
        except (OSError, ValueError) as exc:
            reason = str(exc).replace("\x00", "").strip()
            raise ValueError(f"Native pricing worker unavailable or failed. {reason}") from exc
        worker_ms = elapsed_ms(started)
        with (directory / "trials.csv").open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        device = next((line[5:] for line in log.splitlines() if line.startswith("GPU: ")), None)
        devices = (directory / "devices.txt").read_text() if cli_backend != "cpu" else None
    backends = ["cpu", "gpu"] if cli_backend == "both" else [cli_backend]
    expected = {(b, n, s) for b in backends for n in c.budgets for s in range(c.seed, c.seed + c.repeats)}
    trials, timings = [], []
    for row in rows:
        b, n, seed = row["backend"], int(row["samples"]), int(row["seed"])
        key = b, n, seed
        if key not in expected or int(row["trial"]) != seed - c.seed:
            raise ValueError("Unexpected native workload, seed or duplicate trial")
        expected.remove(key)
        terms = [float(row[k]) for k in ("spot", "strike", "rate", "volatility", "maturity")]
        if terms != [c.spot, c.strike, c.rate, c.volatility, c.maturity_years]:
            raise ValueError("Native contract differs from the requested terms")
        if not math.isclose(float(row["black_scholes"]), reference, abs_tol=1e-12, rel_tol=1e-12):
            raise ValueError("Native analytical reference differs from FES")
        identity = dict(method="cuda" if b == "gpu" else "cpp", payoffs=n, seed=seed)
        price, se = float(row["price"]), float(row["standard_error"])
        if not all(math.isfinite(v) and v >= 0 for v in (price, se)):
            raise ValueError("Invalid native pricing moments")
        trials.append(dict(**identity, price=price, se=se, independent_samples=n))
        timing = dict(**identity, total_ms=float(row["total_ms"]))
        if b == "gpu":
            timing.update(kernel_ms=float(row["kernel_ms"]), d2h_ms=float(row["d2h_ms"]))
            buffers, copied = int(row["device_buffer_bytes"]), int(row["d2h_bytes"])
            if not device or copied != 24 or buffers % copied or buffers < 2 * copied:
                raise ValueError("Incomplete GPU device or reduction metadata")
            trials[-1].update(blocks=buffers // copied - 1, threads_per_block=256,
                              device_buffer_bytes=buffers, d2h_bytes=copied)
        if any(not math.isfinite(v) or v < 0 for k, v in timing.items() if k.endswith("_ms")):
            raise ValueError("Invalid native timing")
        timings.append(timing)
    if expected:
        raise ValueError("Missing native trials")
    return trials, timings, dict(build=build, device=device, gpu_inventory=devices), worker_ms


def benchmark(c, cancel=lambda: False, progress=lambda *_: None, *, expected_build=None):
    started = time.perf_counter()
    reference = values(c.spot, c.strike, c.maturity_years, c.rate, c.volatility)["price"]
    trials, timings, native, worker_ms = [], [], None, None
    if cancel():
        raise InterruptedError()
    if c.backend != "numpy":
        trials, timings, native, worker_ms = native_rows(c, reference, cancel, expected_build)
    terms = c.model_dump(include=set(EuropeanTerms.model_fields))
    plain(c, 10_000, c.seed)
    if any(control_available(c, n) for n in c.budgets):
        monte_carlo(MethodsConfig(**terms, pairs=3976, seed=c.seed))
    for i, n in enumerate(c.budgets):
        for j in range(c.repeats):
            if cancel():
                raise InterruptedError()
            seed = c.seed + j
            begin = time.perf_counter()
            price, se = plain(c, n, seed)
            key = dict(method="numpy", payoffs=n, seed=seed)
            timings.append(dict(**key, total_ms=elapsed_ms(begin)))
            trials.append(dict(**key, price=price, se=se, independent_samples=n))
            if control_available(c, n):
                config = MethodsConfig(**terms, pairs=n // 2 - 1024, seed=seed)
                begin = time.perf_counter()
                estimate = monte_carlo(config)
                key = dict(method="control", payoffs=n, seed=seed)
                timings.append(dict(**key, total_ms=elapsed_ms(begin)))
                trials.append(dict(**key, price=estimate["control_price"], se=estimate["control_se"],
                                   independent_samples=estimate["evaluation_pairs"], pilot_pairs=estimate["pilot_pairs"]))
            progress(i * c.repeats + j + 1, len(c.budgets) * c.repeats)
    by_method = defaultdict(list)
    for row in trials:
        if not all(math.isfinite(row[k]) for k in ("price", "se")):
            raise ValueError("Non-finite estimate under these contract terms")
        by_method[row["method"], row["payoffs"]].append(row)
    summary, performance = [], []
    for (method, n), group in sorted(by_method.items()):
        rmse = math.sqrt(statistics.mean((r["price"] - reference)**2 for r in group))
        summary.append(dict(method=method, payoffs=n, rmse=rmse, target_met=rmse <= c.target_rmse,
                            mean_se=statistics.mean(r["se"] for r in group)))
        times = [r for r in timings if (r["method"], r["payoffs"]) == (method, n)]
        performance.append(dict(method=method, payoffs=n, median_ms=statistics.median(r["total_ms"] for r in times)))
    eligible = [timing for row, timing in zip(summary, performance) if row["target_met"]]
    fastest = min(eligible, key=lambda row: row["median_ms"], default=None)
    return dict(name="European call Monte Carlo benchmark", synthetic=True, native=native,
                host=dict(platform=platform.platform(), processor=platform.processor()),
                rng=dict(numpy=np.random.default_rng().bit_generator.__class__.__name__,
                         cpp="mt19937_64", cuda="Philox4_32_10", precision="binary64"),
                results={"Monte Carlo": dict(reference=reference, summary=summary, trials=trials)},
                measurements=dict(summary=performance, trials=timings, fastest_meeting_target=fastest, native_batch_ms=worker_ms,
                                  engine_batch_ms=elapsed_ms(started)),
                limitations=["Synthetic European call with zero dividends and constant coefficients.",
                             "Timing medians exclude warmup. The native batch includes process startup and warmup.",
                             "Independent seed labels across RNGs do not produce matched paths. RMSE is empirical.",
                             "FES control estimates include 1,024 pilot pairs in the payoff budget."])
