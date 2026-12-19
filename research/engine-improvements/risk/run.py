"""Registered comparison of one-day VaR/ES forecasts on a public industry proxy."""
import argparse
import csv
from datetime import date
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile

import numpy as np

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[2] / "apps" / "engine"
sys.path.insert(0, str(ENGINE))
from qresearch.risk_simulation import covariance_factor, tail_losses

SOURCE = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/5_Industry_Portfolios_daily_CSV.zip"
PROTOCOL = "4c119b5e38e5722cdfad68e0b4b9668dfe28d614276ce1b6e463af4c48060276"
ASSETS = ["Cnsmr", "Manuf", "HiTec", "Hlth", "Other"]
START = "2018-01-01"
STOP = "2026-10-31"
WINDOW = 252
WARM = 60
CONFIDENCE = .95
P = .05
NAV = 100_000
DRAWS = 10_000
SEED = 53021
BLOCK_SEED = 53022
BLOCK_DRAWS = 2_000
BLOCKS = (5, 20)
FOLDS = {
    "retrospective_comparison": ("2020-01-01", "2025-12-31"),
    "dated_2026_test": ("2026-01-01", STOP),
}
METHODS = ("gaussian_252", "fhs_94", "filtered_gaussian_94", "fhs_90", "fhs_97")


def digest(raw):
    return sha256(raw).hexdigest()


def parse_panel(csv_text):
    """Read the named first table; equal-weight, annual and later tables are excluded."""
    lines = iter(csv_text.splitlines())
    for line in lines:
        if line.strip() == "Average Value Weighted Returns -- Daily":
            break
    else:
        raise ValueError("Missing value-weighted daily industry table")
    reader = csv.reader(lines)
    if [s.strip() for s in next(reader, [])] != ["", *ASSETS]:
        raise ValueError("Unexpected industry table header")
    dates, returns = [], []
    previous = ""
    for row in reader:
        if not row or not re.fullmatch(r"[0-9]{8}", row[0].strip()):
            break
        key = row[0].strip()
        d = date(int(key[:4]), int(key[4:6]), int(key[6:8])).isoformat()
        if d <= previous:
            raise ValueError("Duplicate or out-of-order source observation")
        previous = d
        if not START <= d <= STOP:
            continue
        if len(row) != len(ASSETS) + 1:
            raise ValueError("Unexpected row width")
        raw = np.asarray(row[1:], dtype=float)
        if not np.isfinite(raw).all() or np.any(raw <= -100) or np.any(raw == -99.99):
            raise ValueError(f"Missing or invalid source return in study window at {d}")
        dates.append(d)
        returns.append(raw / 100)
    if not returns:
        raise ValueError("No rows in registered study window")
    return np.asarray(dates), np.asarray(returns)


def read_panel(raw):
    with ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        if (len(members) != 1 or
                members[0].filename.casefold() != "5_industry_portfolios_daily.csv" or
                members[0].file_size > 10_000_000):
            raise ValueError("Unexpected industry archive")
        csv_text = archive.read(members[0]).decode("utf-8-sig")
    return parse_panel(csv_text)


def causal_scale(logs, decay):
    """At row i, use EWMA state updated through i-1; no standardization before warmup."""
    std = np.full_like(logs, np.nan)
    state = np.mean(logs[:WARM] ** 2, axis=0)
    for i in range(WARM, len(logs)):
        std[i] = np.sqrt(np.maximum(state, 1e-16))  # 1 bp of 1 bp volatility floor
        state = decay * state + (1 - decay) * logs[i] ** 2
    return std


def losses(logs):
    return -np.expm1(logs).mean(axis=-1)


def gaussian_paths(history, draws):
    _, factor, _ = covariance_factor(np.cov(history, rowvar=False, ddof=1))
    return history.mean(axis=0) + draws @ factor.T


def forecast(simple, targets):
    """Return loss-space forecast pairs and observed losses on matching target dates."""
    matrix = np.asarray(simple, dtype=float)
    if (matrix.ndim != 2 or matrix.shape[1] != len(ASSETS) or
            not np.isfinite(matrix).all() or np.any(matrix <= -1)):
        raise ValueError("Expected matched finite industry returns strictly greater than -1")
    target = np.asarray(targets)
    if (target.ndim != 1 or target.dtype.kind not in "iu" or not len(target) or
            np.any(np.diff(target) <= 0) or target[0] < WARM + WINDOW or target[-1] >= len(matrix)):
        raise ValueError("Targets must be ordered with a full warmup and rolling history")
    logs = np.log1p(matrix)
    decays = {"fhs_94": .94, "fhs_90": .90, "fhs_97": .97}
    scales = {name: causal_scale(logs, decay) for name, decay in decays.items()}
    residuals = {name: logs / v for name, v in scales.items()}
    draws = np.random.default_rng(SEED).standard_normal((DRAWS, matrix.shape[1]))
    predictions = np.empty((len(target), len(METHODS), 2))
    for n, t in enumerate(target):
        history = slice(t - WINDOW, t)
        scenarios = {"gaussian_252": gaussian_paths(logs[history], draws)}
        for name in decays:
            scenarios[name] = residuals[name][history] * scales[name][t]
        scenarios["filtered_gaussian_94"] = (
            gaussian_paths(residuals["fhs_94"][history], draws) * scales["fhs_94"][t]
        )
        for j, name in enumerate(METHODS):
            predictions[n, j] = tail_losses(losses(scenarios[name]), CONFIDENCE)
    return predictions, -matrix[target].mean(axis=1)


def score_terms(realized, var, es):
    l, q, e = np.broadcast_arrays(realized, var, es)
    if not all(np.isfinite(x).all() for x in (l, q, e)) or np.any(e <= 0) or np.any(e < q):
        raise ValueError("FZ0 needs finite risk forecasts, e>0 and e>=q")
    excess = np.maximum(l - q, 0)
    return (
        excess / (P * e) + q / e + np.log(e) - 1,
        (l > q).astype(float) - P,
        e - q - excess / P,
    )


def circular_index(n, length):
    if n < length:
        raise ValueError("Sample is shorter than the registered block length")
    rng = np.random.default_rng(BLOCK_SEED)
    starts = rng.integers(0, n, size=(BLOCK_DRAWS, (n + length - 1) // length))
    return ((starts[..., None] + np.arange(length)) % n).reshape(BLOCK_DRAWS, -1)[:, :n]


def summaries(realized, predictions):
    if len(realized) < 60:
        raise ValueError("Expected at least sixty observations per registered fold")
    scores, coverage, es_residual = score_terms(realized[:, None], *predictions.transpose(2, 0, 1))
    sample = {b: circular_index(len(realized), b) for b in BLOCKS}

    def intervals(x):
        return {str(b): np.quantile(x[idx].mean(axis=1), [.025, .975]).tolist() for b, idx in sample.items()}

    results = {}
    for j, name in enumerate(METHODS):
        q, e = predictions[:, j].T
        breach = realized > q
        delta = scores[:, j] - scores[:, 0]
        results[name] = {
            "fz0_mean": float(scores[:, j].mean()),
            "fz0_delta_vs_gaussian": float(delta.mean()),
            "fz0_delta_interval": None if j == 0 else intervals(delta),
            "breaches": int(breach.sum()),
            "breach_rate": float(breach.mean()),
            "var_calibration_residual": float(coverage[:, j].mean()),
            "var_residual_interval": intervals(coverage[:, j]),
            "es_calibration_residual_usd": float(es_residual[:, j].mean() * NAV),
            "es_residual_interval_usd": intervals(es_residual[:, j] * NAV),
            "mean_var_usd": float(q.mean() * NAV),
            "mean_es_usd": float(e.mean() * NAV),
            "breach_day_mean_loss_usd": float(realized[breach].mean() * NAV) if breach.any() else None,
            "breach_day_mean_es_usd": float(e[breach].mean() * NAV) if breach.any() else None,
        }
    return results


def study(raw):
    if digest((HERE / "PROTOCOL.md").read_bytes()) != PROTOCOL:
        raise ValueError("Protocol does not match the registered bytes")
    dates, returns = read_panel(raw)
    folds = {}
    indices = np.flatnonzero(dates >= "2020-01-01")
    projected, observed = forecast(returns, indices)
    for name, (first, last) in FOLDS.items():
        kept = (dates[indices] >= first) & (dates[indices] <= last)
        if kept.sum() < 60:
            raise ValueError(f"Insufficient original dates for {name}")
        selected = dates[indices][kept]
        folds[name] = dict(first=selected[0], last=selected[-1], observations=int(kept.sum()),
                           methods=summaries(observed[kept], projected[kept]))
    return {
        "schema": 1, "classification": "historical-industry-proxy-not-prospective",
        "source_url": SOURCE, "input_sha256": digest(raw), "protocol_sha256": PROTOCOL,
        "runner_sha256": digest(Path(__file__).read_bytes()),
        "engine_sha256": digest((ENGINE / "qresearch" / "risk_simulation.py").read_bytes()),
        "python_version": sys.version.split()[0], "numpy_version": np.__version__,
        "assets_equal_dollar": ASSETS, "portfolio_usd": NAV, "tail_probability": P,
        "window": WINDOW, "warmup": WARM, "gaussian_draws": DRAWS, "gaussian_seed": SEED,
        "bootstrap_block_lengths": BLOCKS, "bootstrap_seed": BLOCK_SEED, "bootstrap_draws": BLOCK_DRAWS,
        "retained_source_dates": dict(first=dates[0], last=dates[-1], observations=len(dates)),
        "folds": folds,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel", type=Path, required=True)
    parser.add_argument("--out", type=Path, help="Create a new aggregate JSON report; otherwise stdout.")
    args = parser.parse_args()
    raw = args.panel.read_bytes()
    if len(raw) > 10_000_000:
        parser.error("Oversized input archive")
    report = json.dumps(study(raw), indent=2, allow_nan=False) + "\n"
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="\n") as file:
            file.write(report)
    else:
        print(report, end="")


if __name__ == "__main__":
    main()
