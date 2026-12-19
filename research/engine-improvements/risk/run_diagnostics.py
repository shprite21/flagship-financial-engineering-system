"""Replay the registered one-day VaR/ES proxy with finite-sample diagnostics."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import scipy

import coverage_diagnostics as diagnostics
import run as prior

PROTOCOL = "b52dc68bc0204ab40ea49c0ff886fb3f92c00913c962b00ae2a17c24056db418"
HISTORICAL_ARCHIVE = "5c06d24b3212e57f38428a2abf2869fcf61f674026b76faeba5f3c8ac8c3afa9"
PREDECESSOR_COMMIT = "4ae0f8b415c9f557e1a4a733963e9f0d5bf9799d"
PREDECESSOR_RUNNER = "386eeab107357910ae3b69b8297d3733651dcb982d7639bf35d3e4c62aa9666c"
T_NAME = "filtered_student_t_94_df6"
T_DF = 6
T_SCALE_SEED = 53_023
MAX_BYTES = 10_000_000


def student_innovations(gaussian_draws, chi_square_draws):
    """Use one scale per multivariate draw, and adjust to unit covariance."""
    g, x = np.asarray(gaussian_draws, dtype=float), np.asarray(chi_square_draws, dtype=float)
    if (g.ndim != 2 or x.shape != (len(g),) or not np.isfinite(g).all()
            or not np.isfinite(x).all() or (x <= 0).any()):
        raise ValueError("Expected finite normal innovations with matched positive scale draws")
    return g * np.sqrt((T_DF - 2) / x[:, None])


def compare_forecasts(simple, targets):
    """Append the frozen shape comparator without changing prior forecast arms."""
    predictions, realized = prior.forecast(simple, targets)  # also validates chronology/shape
    logs = np.log1p(np.asarray(simple, dtype=float))
    scale = prior.causal_scale(logs, .94)
    residual = logs / scale
    normals = np.random.default_rng(prior.SEED).standard_normal((prior.DRAWS, logs.shape[1]))
    tdraws = student_innovations(normals, np.random.default_rng(T_SCALE_SEED).chisquare(T_DF, prior.DRAWS))
    shape = np.empty((len(targets), 1, 2))
    for i, t in enumerate(targets):
        scenarios = prior.gaussian_paths(residual[t - prior.WINDOW:t], tdraws) * scale[t]
        shape[i, 0] = prior.tail_losses(prior.losses(scenarios), prior.CONFIDENCE)
    return np.concatenate([predictions, shape], axis=1), realized


def summarize_fold(realized, predictions):
    names = (*prior.METHODS, T_NAME)
    nb = len(realized)
    if nb < 60 or predictions.shape != (nb, len(names), 2):
        raise ValueError("Expected all registered arm forecasts on at least sixty aligned observations")
    scores, _, residual = prior.score_terms(realized[:, None], *predictions.transpose(2, 0, 1))
    resamples = {length: prior.circular_index(nb, length) for length in prior.BLOCKS}
    results = {}
    for i, name in enumerate(names):
        var, es = predictions[:, i].T
        hit = realized > var
        tests = diagnostics.var_backtests(hit, ties=int((realized == var).sum()))
        contrasts = {}
        for ctrl in ("gaussian_252", "filtered_gaussian_94"):
            if name == ctrl:
                continue
            diff = scores[:, i] - scores[:, names.index(ctrl)]
            contrasts[ctrl] = {
                "mean": float(diff.mean()),
                "paired_percentile_95_intervals": {
                    str(length): np.quantile(diff[idx].mean(axis=1), [.025, .975]).tolist()
                    for length, idx in resamples.items()
                },
            }
        results[name] = {
            "mean_joint_fz0": float(scores[:, i].mean()), "fz0_change_lower_is_better": contrasts,
            "mean_var_usd": float(var.mean() * prior.NAV), "mean_es_usd": float(es.mean() * prior.NAV),
            "breach_day_mean_loss_usd": float(realized[hit].mean() * prior.NAV) if hit.any() else None,
            "breach_day_mean_es_usd": float(es[hit].mean() * prior.NAV) if hit.any() else None,
            "var_backtests": tests, "es_moment_backtest": diagnostics.es_backtest(residual[:, i], tests, resamples=resamples),
        }
    return results


def study(raw):
    if prior.digest(raw) != HISTORICAL_ARCHIVE:
        raise ValueError("Expected the exact registered October 2026 archive, not a newer vintage or substitute")
    if prior.digest((prior.HERE / "DIAGNOSTICS-PROTOCOL.md").read_bytes()) != PROTOCOL:
        raise ValueError("Diagnostics protocol bytes have changed")
    if (prior.digest((prior.HERE / "PROTOCOL.md").read_bytes()) != prior.PROTOCOL
            or prior.digest(Path(prior.__file__).read_bytes()) != PREDECESSOR_RUNNER):
        raise ValueError("Predecessor protocol or runner bytes have changed")
    dates, returns = prior.read_panel(raw)
    indices = np.flatnonzero(dates >= "2020-01-01")
    projected, observed = compare_forecasts(returns, indices)
    folds = {}
    for fold, (first, last) in prior.FOLDS.items():
        kept = (dates[indices] >= first) & (dates[indices] <= last)
        observed_dates = dates[indices][kept]
        folds[fold] = {
            "first": str(observed_dates[0]), "last": str(observed_dates[-1]), "observations": int(kept.sum()),
            "methods": summarize_fold(observed[kept], projected[kept]),
        }
    return {
        "schema": 1,
        "classification": "reused-revised-vintage-historical-industry-proxy-not-prospective",
        "disposition": "research-diagnostics-only-no-model-promotion",
        "p_values": "unadjusted marginal diagnostics; failure to reject is not a pass",
        "source_url": prior.SOURCE, "source_vintage": "202610", "input_sha256": HISTORICAL_ARCHIVE,
        "protocol_sha256": PROTOCOL, "predecessor_commit": PREDECESSOR_COMMIT,
        "predecessor_protocol_sha256": prior.PROTOCOL, "predecessor_runner_sha256": PREDECESSOR_RUNNER,
        "runner_sha256": prior.digest(Path(__file__).read_bytes()),
        "diagnostics_sha256": prior.digest(Path(diagnostics.__file__).read_bytes()),
        "engine_sha256": prior.digest((prior.ENGINE / "qresearch" / "risk_simulation.py").read_bytes()),
        "runtime": {"python": sys.version.split()[0], "numpy": np.__version__, "scipy": scipy.__version__},
        "parameters": {
            "assets_equal_dollar": prior.ASSETS, "portfolio_usd": prior.NAV, "tail_probability": prior.P,
            "window": prior.WINDOW, "warmup": prior.WARM, "gaussian_draws": prior.DRAWS,
            "gaussian_seed": prior.SEED, "student_degrees_of_freedom": T_DF, "student_scale_seed": T_SCALE_SEED,
            "conditional_coverage_seed": diagnostics.CC_SEED,
            "block_lengths": prior.BLOCKS, "block_draws": prior.BLOCK_DRAWS, "block_seed": prior.BLOCK_SEED,
            "es_minimum_breaches": diagnostics.MIN_ES_HITS, "es_minimum_hit_runs": diagnostics.MIN_ES_RUNS,
        },
        "retained_source_dates": {"first": str(dates[0]), "last": str(dates[-1]), "observations": len(dates)},
        "folds": folds,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel", required=True, type=Path, help="Local official October 2026 ZIP; exact SHA-256 required.")
    dest = parser.add_mutually_exclusive_group()
    dest.add_argument("--out", type=Path, help="Create a new aggregate JSON report; defaults to stdout.")
    dest.add_argument("--verify", type=Path, help="Reconstruct and compare an existing aggregate JSON report.")
    args = parser.parse_args()
    try:
        with args.panel.open("rb") as source:
            raw = source.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("Oversized input archive")
        report = json.dumps(study(raw), indent=2, allow_nan=False) + "\n"
        if args.verify:
            if args.verify.read_text(encoding="utf-8") != report:
                raise ValueError("Aggregate report differs from deterministic replay (check input, source, runtime)")
            print("Verified historical proxy diagnostic report.")
        elif args.out:
            with args.out.open("x", encoding="utf-8", newline="\n") as file:
                file.write(report)
        else:
            print(report, end="")
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
