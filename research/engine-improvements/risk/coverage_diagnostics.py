"""Finite-reference VaR hit diagnostics and a dependence-aware ES moment test."""

from functools import lru_cache
from math import comb

import numpy as np
from scipy.special import xlogy
from scipy.stats import binom

from run import BLOCKS, NAV, P, circular_index

CC_DRAWS = 9_999
CC_SEED = 53_024
MIN_ES_HITS = 10
MIN_ES_RUNS = 5
EPS = 1e-12


def _loglik(k, n, p):
    return xlogy(k, p) + xlogy(n - k, 1 - p)


def _proportion(k, n):
    return np.asarray(k) / np.maximum(n, 1)


def _uc_lr(k, n, probability):
    return np.maximum(0., 2 * (_loglik(k, n, _proportion(k, n)) - _loglik(k, n, probability)))


def _transition_lr(n00, n01, n10, n11, probability=None):
    n0, n1 = n00 + n01, n10 + n11
    pooled = _proportion(n01 + n11, n0 + n1) if probability is None else probability
    distinct = _loglik(n01, n0, _proportion(n01, n0)) + _loglik(n11, n1, _proportion(n11, n1))
    return np.maximum(0., 2 * (distinct - _loglik(n01 + n11, n0 + n1, pooled)))


def _transition_counts(hits):
    before, after = hits[..., :-1], hits[..., 1:]
    n11 = (before & after).sum(axis=-1)
    n01 = after.sum(axis=-1) - n11
    n10 = before.sum(axis=-1) - n11
    return before.shape[-1] - n01 - n10 - n11, n01, n10, n11


def _conditional_order_p(n, k, observed):
    """Exact independence reference over all binary orders containing k hits."""
    zero = n - k
    transitions, weights = [], []
    for first in (0, 1):
        for last in (0, 1):
            for one_runs in range(1, k + 1):
                zero_runs = one_runs + 1 - first - last
                if 1 <= zero_runs <= zero:
                    transitions.append((zero - zero_runs, one_runs - first, one_runs - last, k - one_runs))
                    weights.append(comb(k - 1, one_runs - 1) * comb(zero - 1, zero_runs - 1))
    mass = comb(n, k)
    if sum(weights) != mass:
        raise AssertionError("Run compositions must partition every binary placement")
    lr = _transition_lr(*np.asarray(transitions, dtype=int).T)
    return sum(weight for weight, keep in zip(weights, lr >= observed - EPS, strict=True) if keep) / mass


@lru_cache(maxsize=16)
def _conditional_coverage_reference(n, first, probability):
    """IID Bernoulli reference conditional on the same first observed bit."""
    rng = np.random.default_rng(CC_SEED)
    result = np.empty(CC_DRAWS)
    for start in range(0, CC_DRAWS, 256):
        stop = min(start + 256, CC_DRAWS)
        paths = np.empty((stop - start, n), dtype=bool)
        paths[:, 0] = first
        paths[:, 1:] = rng.random((stop - start, n - 1)) < probability
        result[start:stop] = _transition_lr(*_transition_counts(paths), probability=probability)
    result.flags.writeable = False
    return result


def var_backtests(hits, *, probability=P, ties=0):
    """Separate total coverage, first-order independence, and their joint null."""
    hits = np.asarray(hits)
    if hits.ndim != 1 or hits.dtype.kind != "b" or len(hits) < 2:
        raise ValueError("Expected at least two Boolean observations in one chronological fold")
    if not 0 < probability < 1 or not 0 <= ties <= int((~hits).sum()):
        raise ValueError("Invalid probability or VaR ties")
    n = len(hits)
    k = int(hits.sum())
    n00, n01, n10, n11 = counts = tuple(int(x) for x in _transition_counts(hits))
    pooled = (n01 + n11) / (n - 1)
    transition_row_sizes = np.asarray([n00 + n01, n10 + n11], dtype=float)
    expected = transition_row_sizes[:, None] * np.asarray([1 - pooled, pooled])
    uc = float(_uc_lr(k, n, probability))
    joint = float(_transition_lr(*counts, probability=probability))
    insufficient_independence = min(k, n - k, n00 + n01, n10 + n11) < 2
    lr_ind = None if insufficient_independence else float(_transition_lr(*counts))
    p_cov = p_ind = p_joint = None
    if not ties:
        xs = np.arange(n + 1)
        keep = _uc_lr(xs, n, probability) >= uc - EPS
        p_cov = min(1., float(binom.pmf(xs[keep], n, probability).sum()))
        if lr_ind is not None:
            p_ind = _conditional_order_p(n, k, lr_ind)
        reference = _conditional_coverage_reference(n, bool(hits[0]), probability)
        p_joint = float((1 + np.count_nonzero(reference >= joint - EPS)) / (CC_DRAWS + 1))
    return {
        "observations": n,
        "breaches": k,
        "breach_rate": k / n,
        "var_ties": ties,
        "inference_withheld_for_exact_var_ties": bool(ties),
        "hit_runs": int(hits[0]) + n01,
        "transitions": dict(zip(("n00", "n01", "n10", "n11"), counts, strict=True)),
        "expected_transition_cells_under_iid_pooled": expected.tolist(),
        "sparse_transition_cells": bool(np.any(expected < 5)),
        "kupiec_unconditional": {"lr": uc, "p_exact_binomial_lr": p_cov},
        "christoffersen_independence": {
            "lr": lr_ind, "p_exact_conditional_order": p_ind,
            "insufficient_independence_information": insufficient_independence,
        },
        "christoffersen_conditional_coverage": {
            "lr": joint, "transition_only_coverage_lr": float(_uc_lr(n01 + n11, n - 1, probability)),
            "p_mc_conditional_on_first_hit": p_joint, "iid_null_draws": CC_DRAWS,
        },
    }


def es_backtest(residual, var_report, *, resamples=None):
    """Two-sided and underestimation diagnostics of the unconditional ES moment."""
    residual = np.asarray(residual, dtype=float)
    if (residual.ndim != 1 or len(residual) != var_report["observations"]
            or len(residual) < max(BLOCKS) or not np.isfinite(residual).all()):
        raise ValueError("ES residuals must be finite and aligned with the VaR backtest")
    mean = float(residual.mean())
    output = {"mean_residual_usd": mean * NAV, "block_results": {}}
    reason = None
    if var_report["var_ties"]:
        reason = "var_ties"
    elif var_report["breaches"] < MIN_ES_HITS:
        reason = "insufficient_breaches"
    elif var_report["hit_runs"] < MIN_ES_RUNS:
        reason = "insufficient_breach_runs"
    if reason:
        output.update(inference_available=False, withheld_reason=reason, agreement_below_05=None)
        return output
    if resamples is None:
        resamples = {length: circular_index(len(residual), length) for length in BLOCKS}
    for length in BLOCKS:
        centered = (residual - mean)[resamples[length]].mean(axis=1)
        if np.ptp(centered) <= EPS:
            output["block_results"][str(length)] = {"withheld_reason": "degenerate_block_means"}
            continue
        low, high = np.quantile(centered, [.025, .975])
        total = len(centered) + 1
        output["block_results"][str(length)] = {
            "basic_95_interval_usd": [(mean - high) * NAV, (mean - low) * NAV],
            "p_two_sided_centered": float((1 + (np.abs(centered) >= abs(mean) - EPS).sum()) / total),
            "p_underestimation_centered": float((1 + (centered <= mean + EPS).sum()) / total),
        }
    output["inference_available"] = all("withheld_reason" not in x for x in output["block_results"].values())
    output["agreement_below_05"] = None
    if output["inference_available"]:
        output["agreement_below_05"] = {
            label: all(x[key] < .05 for x in output["block_results"].values())
            for label, key in (("two_sided", "p_two_sided_centered"), ("underestimation", "p_underestimation_centered"))
        }
    return output
