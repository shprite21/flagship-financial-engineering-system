import json
from pathlib import Path
import subprocess
import sys

import pytest

from qresearch import compute_tasks as compute


def test_resource_plan_caps_workers(monkeypatch):
    monkeypatch.setattr(compute, "cpu_limit", lambda: (3, "test"))
    experiment = compute.Experiment(samples=100_000, trials=4)
    plan = compute.plan(experiment, compute.Resources(workers=4, array_budget_mib=13))
    assert plan["worker_limits"] == {
        "logical_cpus": 3, "modeled_arrays": 2, "requested": 4, "trials": 4
    }
    assert plan["workers"] == 2
    assert plan["payoffs"] == 400_000
    assert plan["modeled_peak_array_bytes"] == 12_800_000
    with pytest.raises(ValueError, match="cannot accommodate"):
        compute.plan(experiment, compute.Resources(array_budget_mib=1))


@pytest.mark.parametrize("parameters", [
    {"seed": 2**32 - 1, "trials": 2},
    {"samples": 1_000_000, "trials": 9},
    {"samples": True},
    {"strike": float("inf")},
    {"volatility": float("nan")},
])
def test_invalid_and_oversized_experiments_retire_without_dispatch(parameters):
    with pytest.raises(ValueError):
        compute.Experiment(**parameters)


def test_serial_parallel_results_and_identity_match(monkeypatch):
    monkeypatch.setattr(compute, "cpu_limit", lambda: (2, "test"))
    experiment = compute.Experiment(samples=40_000, trials=3)
    one = compute.run(experiment, compute.Resources(workers=1))
    two = compute.run(experiment, compute.Resources(workers=2))
    assert two["execution"]["workers"] == 2
    assert one["result"] == two["result"]
    assert one["result_sha256"] == two["result_sha256"]
    assert one["experiment_id"] == two["experiment_id"]
    assert not ({"username", "hostname", "path", "environment"} & two["runtime"].keys())
    assert [i["seed"] for i in two["result"]["trials"]] == [42, 43, 44]
    for record in two["result"]["trials"]:
        assert abs(record["value_per_unit"] - two["result"]["analytic_value_per_unit"]) <= (
            4 * record["standard_error_per_unit"]
        )


def cli(*args):
    return subprocess.run(
        [sys.executable, "-B", "-m", "qresearch.compute_tasks", *args],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=25
    )


def test_cli_outputs_json_and_rejects_unregistered_work():
    passed = cli("run", "--samples", "200", "--trials", "2", "--volatility", "0")
    assert passed.returncode == 0, passed.stderr
    report = json.loads(passed.stdout)
    assert report["task"] == compute.TASK and report["synthetic"] is True
    assert report["execution"]["backend"] == "cpu"
    assert report["result"]["trials"][0]["value_per_unit"] == pytest.approx(
        report["result"]["analytic_value_per_unit"], abs=2e-14
    )
    for args in [("plan", "--workers", "5"), ("run", "--backend", "cuda"),
                 ("run", "--command", "echo"), ("run", "--samples", "1")]:
        rejected = cli(*args)
        assert rejected.returncode == 2 and not rejected.stdout
