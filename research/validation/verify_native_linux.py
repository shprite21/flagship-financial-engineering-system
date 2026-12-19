"""Verify native or ARIMA regressions on a fresh Linux copy of the engine."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ENGINE = Path(__file__).resolve().parents[2] / "apps/engine"
TESTS = [
    "tests/test_consolidated_modules.py::test_native_original_invariants_and_hand_calculation",
    "tests/test_consolidated_modules.py::test_native_reproducibility_zero_cash_and_replay",
    "tests/test_consolidated_modules.py::test_native_validates_each_row_and_warmups",
    "tests/test_consolidated_modules.py::test_benchmark_keeps_completed_observations_after_later_failure",
    "tests/test_qresearch_options.py::test_cpp_reference_values_and_shared_boundary_masks",
]
ARIMA_TESTS = [
    "tests/test_econometrics.py::test_seasonal_random_walk_matches_independent_lagged_forecast",
    "tests/test_qresearch_modeling.py::test_forecast_same_dates_first_naive_and_future_perturbation",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dependencies", type=Path, help="Isolated installed Linux wheels")
    parser.add_argument("output", type=Path, help="New evidence directory")
    parser.add_argument("--arima-only", action="store_true", help="Run the two ARIMA tests separately")
    parser.add_argument("--extra", type=Path, action="append", default=[], help="Additional pinned Linux wheel directory")
    args = parser.parse_args()
    if sys.platform != "linux" or sys.version_info[:2] != (3, 12):
        parser.error("Run with Linux Python 3.12")
    packages = [str(p.resolve(strict=True)) for p in [args.dependencies, *args.extra]]
    tests = ARIMA_TESTS if args.arima_only else TESTS
    destination = args.output.resolve()
    destination.mkdir(parents=True, exist_ok=False)
    installed = {}
    for dist in importlib.metadata.distributions(path=packages):
        name = dist.name.lower().replace("-", "_")
        if name in installed:
            parser.error(f"Duplicate package {name}")
        installed[name] = dist.version
    pins = dict(line.lower().replace("-", "_").split("==", 1)
                for line in (ENGINE / "requirements.lock.txt").read_text().splitlines() if "==" in line)
    required = {"pytest", "statsmodels", "scipy", "patsy"} if args.arima_only else {"pytest", "ziglang"}
    if any(pins.get(name) != version for name, version in installed.items()) or not required.issubset(installed):
        parser.error("Use the pinned native test dependencies")
    with tempfile.TemporaryDirectory(prefix="fes-native-") as directory:
        root = Path(directory)
        copy = root / "apps/engine"
        files = {}
        for sub in ("data", "evidence", "qmodules", "qresearch", "tests"):
            for path in (ENGINE / sub).rglob("*"):
                if path.suffix not in {".py", ".cpp", ".hpp", ".cu", ".json"} or not path.is_file():
                    continue
                name = path.relative_to(ENGINE)
                target = copy / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
                files[str(name)] = hashlib.sha256(target.read_bytes()).hexdigest()
        for name in ("pyproject.toml", "requirements.lock.txt"):
            shutil.copyfile(ENGINE / name, copy / name)
            files[name] = hashlib.sha256((copy / name).read_bytes()).hexdigest()
        record = dict(python=sys.version, installed=installed, tests=tests, files=files)
        (destination / "inputs.json").write_text(json.dumps(record, indent=2))
        env = dict(PATH=os.defpath, HOME=directory, TMPDIR=directory, PYTHONPATH=os.pathsep.join(packages),
                   PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                   OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", LANG="C.UTF-8")
        return subprocess.run([sys.executable, "-m", "pytest", *tests, "--tb=short",
                               "--junitxml", str(destination / "native.xml")], cwd=copy, env=env,
                              stdin=subprocess.DEVNULL, timeout=800, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
