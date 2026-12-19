"""Paired exact-HMM factorial reporting; never chooses a specification.

Numerical conventions follow the existing `qresearch.regime_turnover` paired
block comparison and Bailey–López de Prado (2014) for the separate, explicitly
IID-only grid-count Sharpe sensitivity: https://ssrn.com/abstract=2460551.
"""

from datetime import date
from math import sqrt

import numpy as np
from scipy.stats import kurtosis, norm, skew

ARMS = ("static_daily", "static_sparse", "hmm_daily", "hmm_sparse")
CONTRASTS = {
    "hmm_sparse_vs_static_daily": (-1, 0, 0, 1),
    "hmm_sparse_vs_hmm_daily": (0, 0, -1, 1),
    "hmm_sparse_vs_static_sparse": (0, -1, 0, 1),
    "static_sparse_vs_static_daily": (-1, 1, 0, 0),
    "hmm_daily_vs_static_daily": (-1, 0, 1, 0),
    "average_sparse_effect": (-.5, .5, -.5, .5),
    "average_hmm_effect": (-.5, -.5, .5, .5),
    "hmm_by_sparse_difference_in_differences": (1, -1, -1, 1),
}
BLOCKS = (10, 20, 40)
PRIMARY_BLOCK = 20
DRAWS = 3_999
SEED = 6_932
ANNUAL = 252
MINIMUM_OBSERVATIONS = 60
MINIMUM_BLOCKS = 4
MIN_VALID_DRAWS = .95
GRID_SIZE = 27
SD_FLOOR = 1e-12


def _dates(values):
    values = tuple(values)
    if (not 2 <= len(values) <= 10_000
            or any(not isinstance(d, str) or date.fromisoformat(d).isoformat() != d for d in values)
            or any(a >= b for a, b in zip(values, values[1:]))):
        raise ValueError("Expected 2–10000 canonical ISO dated sessions, strictly increasing")
    return values


def _returns(values, n, label):
    array = np.asarray(values, dtype=float)
    if array.shape != (n,) or not np.isfinite(array).all() or (array <= -1).any():
        raise ValueError(f"{label}: require one finite simple net return > -1 for each registered session")
    if (np.abs(array) > 1e6).any():
        raise ValueError(f"{label}: implausible equity daily return magnitude; check amount, percent and decimal units")
    return array


def _sharpe(sample):
    sample_vol = float(sample.std(ddof=1))
    return float(sample.mean() / sample_vol) if sample_vol > SD_FLOOR else None


def _resampled_moments(matrix, length):
    """One shared date draw across all arms; circular blocks preserve local order."""
    n, columns = matrix.shape
    days = np.full((n + length - 1) // length, length)
    days[-1] = n - (len(days) - 1) * length
    starts = np.random.default_rng(SEED).integers(n, size=(DRAWS, len(days)))
    # Prefix sums keep memory O(draws * n/length * columns), not O(draws*n*columns).
    center = matrix.mean(axis=0)
    residual = matrix - center
    extended = np.concatenate([residual, residual[:length]], axis=0)
    cumulative = np.vstack([np.zeros(columns), np.cumsum(extended, axis=0)])
    squares = np.vstack([np.zeros(columns), np.cumsum(extended**2, axis=0)])
    totals = (cumulative[starts + days] - cumulative[starts]).sum(axis=1)
    quadratic = (squares[starts + days] - squares[starts]).sum(axis=1)
    mean = totals / n + center
    vol = np.sqrt(np.maximum(0, (quadratic - totals**2 / n) / (n - 1)))
    with np.errstate(divide="ignore", invalid="ignore"):
        sharpe = np.where(vol > SD_FLOOR, mean * sqrt(ANNUAL) / vol, np.nan)
    return mean, sharpe


def _band(samples):
    return np.quantile(samples, [.025, .975]).tolist()


def _pair_inputs(dates, value, label):
    """Optional per-arm/sharpe-ledger dates guard against equal-size shifted inputs."""
    if isinstance(value, dict):
        if value.keys() != {"dates", "returns"} or _dates(value["dates"]) != dates:
            raise ValueError(f"{label}: mismatched per-series dates; no intersection or imputation")
        value = value["returns"]
    return _returns(value, len(dates), label)


def factorial_inference(*, dates, arms):
    """Matched 2×2 effects of net returns on one exact session vector.

    Values may be aligned one-dimensional return sequences, `None`, or
    `{"dates": ..., "returns": ...}` for independent per-series date validation.
    The caller is responsible for constructing the eligible dates once and not
    relabeling ledgers when passing a plain sequence.
    """
    days = _dates(dates)
    if set(arms) != set(ARMS):
        raise ValueError("Expected the four frozen factorial arms; use None explicitly for an unavailable arm")
    n = len(days)
    arrays = {arm: _pair_inputs(days, arms[arm], arm) for arm in ARMS if arms[arm] is not None}
    active = tuple(arrays)
    columns = {arm: i for i, arm in enumerate(active)}
    sharpe = {arm: _sharpe(values) for arm, values in arrays.items()}
    eligible = [length for length in BLOCKS if n >= max(MINIMUM_OBSERVATIONS, MINIMUM_BLOCKS * length)]
    matrix = np.column_stack(tuple(arrays.values())) if arrays else np.empty((n, 0))
    boot = {length: _resampled_moments(matrix, length) for length in eligible} if active else {}
    effects = {}
    for name, coefficients in CONTRASTS.items():
        weights = {arm: w for arm, w in zip(ARMS, coefficients, strict=True) if w}
        missing = [arm for arm in weights if arm not in arrays]
        out = {
            "coefficients": weights, "missing_arms": missing, "mean_net_bps_per_session": None,
            "delta_annual_sharpe": None, "intervals_by_block_sessions": {},
        }
        effects[name] = out
        if missing:
            out["withheld_reason"] = "missing_factorial_arm"
            continue
        idx = [columns[a] for a in weights]
        w = np.fromiter(weights.values(), dtype=float)
        out["mean_net_bps_per_session"] = float((matrix[:, idx] @ w).mean() * 10_000)
        points = [sharpe[a] for a in weights]
        if all(x is not None for x in points):
            out["delta_annual_sharpe"] = float(np.dot(points, w) * sqrt(ANNUAL))
        for length in BLOCKS:
            entry = {
                "mean_net_bps_95_pct": None, "delta_annual_sharpe_95_pct": None, "valid_sharpe_draws": 0,
            }
            out["intervals_by_block_sessions"][str(length)] = entry
            if length not in boot:
                entry["withheld_reason"] = "insufficient_observations_for_block_length"
                continue
            boot_means, boot_sharpes = boot[length]
            entry["mean_net_bps_95_pct"] = _band((boot_means[:, idx] @ w) * 10_000)
            valid = np.isfinite(boot_sharpes[:, idx]).all(axis=1)
            entry["valid_sharpe_draws"] = int(valid.sum())
            if out["delta_annual_sharpe"] is not None and valid.sum() >= MIN_VALID_DRAWS * DRAWS:
                entry["delta_annual_sharpe_95_pct"] = _band(boot_sharpes[valid][:, idx] @ w)
            else:
                entry["sharpe_withheld_reason"] = (
                    "zero_variance_arm" if out["delta_annual_sharpe"] is None else "insufficient_finite_resamples"
                )
    return {
        "matched_sessions": n, "first_session": days[0], "last_session": days[-1],
        "arm_daily_sharpes": {name: sharpe.get(name) for name in ARMS},
        "effects": effects, "contrast_sign": "positive favors positive-coefficient arms",
        "assumptions": (
            "Conditional on matched observed net daily returns and weak dependence; breaks, overlapping "
            "research, strategy selection and schedule implementation are not solved by these pointwise intervals. "
            "Sharpe effects combine arm Sharpes, not the Sharpe of a spread return. No independent trade draws."
        ),
        "bootstrap": {
            "method": "paired-circular-block-percentile", "block_sessions": list(BLOCKS),
            "primary_block_sessions": PRIMARY_BLOCK, "draws": DRAWS, "seed": SEED,
            "minimum_sessions": MINIMUM_OBSERVATIONS, "minimum_blocks": MINIMUM_BLOCKS,
            "minimum_share_valid_sharpe_draws": MIN_VALID_DRAWS, "intervals": "pointwise_not_multiplicity_adjusted",
        },
        "annual_sharpe_sessions": ANNUAL, "risk_free_return_in_excess_returns": 0,
    }


def grid_dsr(*, dates, trials, expected_trial_ids, primary_trial_id):
    """Audit all 27 selections (including failures), then compute an IID-only sensitivity.

    Each trial maps to `(net_returns_or_None, failure_reason_or_None)`. A return
    payload may carry its own dates in the same format as `factorial_inference`.
    Exactly one predeclared primary is evaluated, irrespective of its rank.
    """
    days = _dates(dates)
    expected = tuple(expected_trial_ids)
    if (len(expected) != GRID_SIZE or len(set(expected)) != GRID_SIZE
            or any(not isinstance(key, str) or not key.strip() for key in expected)
            or set(expected) != set(trials) or primary_trial_id not in expected):
        raise ValueError("Exact 3×3×3 study requires all 27 distinct registered trial IDs and a registered primary")
    rows, scores = [], []
    primary_returns = None
    for key in expected:
        values, reason = trials[key]
        if values is None:
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError(f"{key}: absent returns must have an explicit nonempty failure reason")
            rows.append({"id": key, "status": "not_scored", "reason": reason, "daily_sharpe": None})
            continue
        if reason is not None:
            raise ValueError(f"{key}: a present return series cannot also be marked unobserved")
        series = _pair_inputs(days, values, key)
        sr = _sharpe(series)
        if sr is None:
            rows.append({"id": key, "status": "not_scored", "reason": "zero_return_variance", "daily_sharpe": None})
            continue
        rows.append({"id": key, "status": "scored", "reason": None, "daily_sharpe": sr})
        scores.append(sr)
        if key == primary_trial_id:
            primary_returns = series
    result = {
        "registered_trials": GRID_SIZE, "scored_trials": len(scores), "retained_unscored_trials": GRID_SIZE - len(scores),
        "primary_trial_id": primary_trial_id, "trial_rows": rows, "matched_sessions": len(days),
        "primary_daily_sharpe": None if primary_returns is None else _sharpe(primary_returns),
        "dsr": None, "withheld_reason": None, "used_trial_count_in_iid_sensitivity": None,
        "effective_independent_trial_count_estimated": False,
        "unrecorded_prior_search_included": False,
        "sensitivity_scope": (
            "Assume IID observations and 27 independent trials as an illustrative grid-count input, "
            "not an estimated effective count or confirmation. The grid is correlated, returns can be "
            "dependent, and earlier/unregistered searches are not counted. Does not license "
            "selecting across costs, universes, periods, or rows. See paired block intervals for "
            "dependence-aware effect uncertainty."
        ),
        "source": "https://ssrn.com/abstract=2460551",
    }
    if len(scores) != GRID_SIZE:
        result["withheld_reason"] = "complete_finite_27_trial_dispersion_unavailable"
        return result
    if len(days) < MINIMUM_OBSERVATIONS:
        result["withheld_reason"] = "insufficient_observations_for_iid_sensitivity"
        return result
    dispersion = float(np.std(scores, ddof=1))
    result["trial_daily_sharpe_sample_sd"] = dispersion
    if dispersion <= SD_FLOOR:
        result["withheld_reason"] = "zero_cross_trial_sharpe_variance"
        return result
    sr = result["primary_daily_sharpe"]
    skewness = float(skew(primary_returns, bias=True))
    pearson = float(kurtosis(primary_returns, fisher=False, bias=True))
    multiplier = ((1 - np.euler_gamma) * norm.ppf(1 - 1 / GRID_SIZE)
                  + np.euler_gamma * norm.ppf(1 - 1 / (GRID_SIZE * np.e)))
    benchmark = float(dispersion * multiplier)
    denominator = 1 - skewness * sr + (pearson - 1) * sr**2 / 4
    if not np.isfinite(denominator) or denominator <= 0:
        result["withheld_reason"] = "nonpositive_or_nonfinite_sharpe_moment_variance"
        return result
    result.update({
        "dsr": float(norm.cdf((sr - benchmark) * sqrt((len(days) - 1) / denominator))),
        "benchmark_daily_sharpe": benchmark, "used_trial_count_in_iid_sensitivity": GRID_SIZE,
        "primary_skewness": skewness, "primary_pearson_kurtosis": pearson,
        "primary_sharpe_moment_variance_factor": denominator,
    })
    return result
