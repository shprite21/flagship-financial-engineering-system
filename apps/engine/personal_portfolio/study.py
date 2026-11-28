"""Retrospective next-session variance comparison for point-in-time holdings."""

from collections import Counter
from datetime import date
from math import isfinite, sqrt
from statistics import NormalDist

import numpy as np


SHRINKAGE = 0.25
HAC_LAGS = 5


def _date_label(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Use ISO business dates (YYYY-MM-DD)")
    return value


def _paired_summary(rows, offsets):
    count = len(rows)
    summary = dict(observations=count, sample_mean_loss=None, shrinkage_mean_loss=None,
                   difference=None, ci95=None, hac_lags=HAC_LAGS, conclusion="Insufficient scored forecasts")
    if not count:
        return summary
    loss = np.array([[r["sample_loss"], r["shrinkage_loss"]] for r in rows])
    differences = loss[:, 1] - loss[:, 0]
    delta = float(differences.mean())
    summary.update(sample_mean_loss=float(loss[:, 0].mean()), shrinkage_mean_loss=float(loss[:, 1].mean()),
                   difference=delta)
    if count < 60:
        summary["conclusion"] = "At least 60 scored forecasts are required for the paired interval"
        return summary
    if np.all(differences == 0):
        summary["conclusion"] = "Identical paired losses on every scored date"
        return summary
    # Calendar-time Bartlett weights, including gaps. A missing score contributes
    # no estimating equation; it cannot turn nonadjacent dates into neighbors.
    deviations = np.zeros(offsets[-1] - offsets[0] + 1)
    deviations[np.asarray(offsets) - offsets[0]] = differences - delta
    variance_sum = float(deviations @ deviations)
    for lag in range(1, HAC_LAGS + 1):
        gamma = float(deviations[lag:] @ deviations[:-lag])
        variance_sum += 2 * (1 - lag / (HAC_LAGS + 1)) * gamma
    if variance_sum <= 0:
        summary["conclusion"] = "Paired long-run variance is degenerate"
        return summary
    width = NormalDist().inv_cdf(.975) * sqrt(variance_sum) / count
    summary["ci95"] = [delta - width, delta + width]
    if delta + width < 0:
        summary["conclusion"] = "Shrinkage had lower paired loss over this window"
    elif delta - width > 0:
        summary["conclusion"] = "Sample covariance had lower paired loss over this window"
    else:
        summary["conclusion"] = "Inconclusive; the paired interval includes zero"
    return summary


def forecast_study(marks, weights, *, lookback=60, start=None, end=None, sessions=None):
    """Forecast a frozen close basket and score its subsequent close-to-close return.

    marks and weights map ISO dates to instrument/value dictionaries. Supply a
    complete eligible exchange-session grid (including sessions lacking marks)
    for an exchange-session horizon. Without it the horizon is one supplied date.
    Caller supplies point-in-time, distribution/split-consistent mark histories.
    Weights must include all risky assets and use total NAV as denominator.
    start and end are inclusive *outcome* dates. No values are forward-filled.
    """
    if isinstance(lookback, bool) or not isinstance(lookback, int) or not 2 <= lookback <= 756:
        raise ValueError("Lookback must be 2–756 completed return observations")
    dates = sorted(_date_label(d) for d in (marks if sessions is None else sessions))
    if len(set(dates)) != len(dates):
        raise ValueError("Session dates must be unique")
    if start is not None:
        _date_label(start)
    if end is not None:
        _date_label(end)
    if start and end and start > end:
        raise ValueError("Evaluation start must precede its end")
    if dates:
        start = start or dates[min(lookback + 1, len(dates)-1)]
        end = end or dates[-1]
    protocol = {
        "version": 1, "mode": "Retrospective walk-forward", "lookback": lookback,
        "start": start, "end": end, "horizon": "Next supplied session" if sessions is not None else "Next supplied mark date",
        "universe": "All positive-weight instruments held at each decision close; residual INR cash earns zero",
        "sample": "Trailing simple-return covariance, sample mean removed, denominator T−1",
        "shrinkage": SHRINKAGE, "target": "Diagonal of the same sample covariance",
        "loss": "Squared error versus squared next-session frozen-basket return, daily mean assumed zero",
        "missing": "Full common trailing window; skip the whole basket for missing marks or unsupported weights",
        "inference": "95% two-sided asymptotic paired Bartlett HAC, five calendar-observation lags, minimum 60 scores",
    }
    rows, skipped, offsets, unscored = [], [], [], []
    for i in range(len(dates) - 1):
        decision, outcome = dates[i:i+2]
        if not start <= outcome <= end:
            continue
        def skip(reason):
            skipped.append(dict(decision=decision, outcome=outcome, reason=reason))

        if i < lookback:
            skip("Insufficient trailing sessions")
            continue
        if decision not in weights:
            skip("Missing dated closing weights")
            continue
        try:
            basket = {asset: float(w) for asset, w in weights[decision].items()}
        except (TypeError, ValueError, AttributeError, OverflowError):
            skip("Invalid closing weights")
            continue
        if any(not isfinite(w) or w < 0 for w in basket.values()) or sum(basket.values()) > 1 + 1e-10:
            skip("Long-only, unlevered closing NAV weights required")
            continue
        basket = {asset: basket[asset] for asset in sorted(basket) if basket[asset] > 0}
        if not basket:
            skip("No risky holdings")
            continue
        w = np.array(list(basket.values()))

        def prices(days):
            try:
                panel = np.array([[marks[d][a] for a in basket] for d in days], dtype=float)
            except (TypeError, ValueError, KeyError, OverflowError):
                return None
            return panel if np.isfinite(panel).all() and (panel > 0).all() else None

        history = prices(dates[i-lookback:i+1])
        if history is None:
            skip("Missing or invalid common training mark")
            continue
        returns = history[1:] / history[:-1] - 1
        # w'Sw = sample variance of the basket. Computing projections directly
        # also handles singular covariance and avoids materializing a dense matrix.
        sample = float(np.var(returns @ w, ddof=1))
        diagonal = float(np.var(returns, axis=0, ddof=1) @ (w*w))
        shrunk = (1-SHRINKAGE)*sample + SHRINKAGE*diagonal
        record = dict(decision=decision, outcome=outcome, window_start=dates[i-lookback],
                      frozen_weights=basket, sample_variance=sample, shrinkage_variance=shrunk)
        next_marks = prices([outcome])
        if next_marks is None:
            skip("Missing or invalid outcome mark")
            unscored.append(record)
            continue
        realized = float((next_marks[0]/history[-1] - 1) @ w)
        target = realized**2
        record.update(basket_return=realized, realized_squared_return=target,
                      sample_loss=(sample-target)**2, shrinkage_loss=(shrunk-target)**2)
        rows.append(record)
        offsets.append(i)
    return dict(protocol=protocol, summary=_paired_summary(rows, offsets), observations=rows,
                unscored_forecasts=unscored, exclusions=skipped,
                exclusion_counts=dict(Counter(r["reason"] for r in skipped)))
