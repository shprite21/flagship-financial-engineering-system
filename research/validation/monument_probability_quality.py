"""Score existing, verified synthetic Monument forecast exports without changing the model."""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from math import fsum, isclose, isfinite, log
from pathlib import Path
import sys

ENGINE = Path(__file__).resolve().parents[2] / "apps" / "engine"
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

from evidence.storage import digest
from monument import forecast, forecasts

VERSION = 1
MIN_COMPLETE_LABELS = 10
BINS = 10
LOG_FLOOR = 1e-12
MAX_EXPORT = 2_000_000
TRAINS = ("uniform", "warmup_frequency")


def control(closes, horizon):
    """Class frequency fit once, with add-one smoothing and the same missing-path rule."""
    warmup = closes[:forecast.WINDOW]
    counts = Counter()
    missing = 0
    for i in range(len(warmup) - horizon):
        path = warmup[i:i + horizon + 1]
        if any(row.spot is None for row in path):
            missing += 1
            continue
        counts[forecast.classify(path[0].spot, path[-1].spot)] += 1
    complete = sum(counts.values())
    return dict(
        trained_through=warmup[-1].end.isoformat() if warmup else None,
        possible_windows=complete + missing,
        complete_windows=complete,
        missing_windows=missing,
        counts={label: counts[label] for label in forecast.DIRECTIONS},
        probabilities=[(counts[label] + 1.0) / (complete + len(forecast.DIRECTIONS))
                       for label in forecast.DIRECTIONS] if complete >= MIN_COMPLETE_LABELS else None,
        unavailable_reason=None if complete >= MIN_COMPLETE_LABELS else "insufficient_complete_warmup_labels",
    )


def score(p, realized):
    if (len(p) != len(forecast.DIRECTIONS) or realized not in forecast.DIRECTIONS
            or not all(isfinite(v) and 0 <= v <= 1 for v in p) or not isclose(fsum(p), 1., abs_tol=1e-12, rel_tol=0)):
        raise ValueError("Invalid categorical probabilities or class")
    i = forecast.DIRECTIONS.index(realized)
    return (
        fsum((v - float(j == i))**2 for j, v in enumerate(p)),
        -log(max(LOG_FLOOR, p[i])),
        p[i] < LOG_FLOOR,
    )


def summarize(model, rows, unavailable_reason=None):
    # rows is the same ordered scored subset for every available arm.
    if not rows:
        return dict(model=model, count=0, brier=None, floored_log_loss=None, clipped_labels=None,
                    reliability=None, unavailable_reason=unavailable_reason or "no_identical_mature_targets")
    outcomes = [score(p, label) for p, label in rows]
    reliability = {}
    for k, name in enumerate(forecast.DIRECTIONS):
        cells = [[] for _ in range(BINS)]
        for p, label in rows:
            # Left-closed bins; the final bin includes exactly 1.
            cells[min(BINS - 1, int(BINS * p[k]))].append((p[k], label == name))
        reliability[name] = [dict(low=i / BINS, high=(i + 1) / BINS,
                                  count=len(cell),
                                  mean_probability=fsum(x for x, _ in cell) / len(cell) if cell else None,
                                  event_rate=fsum(y for _, y in cell) / len(cell) if cell else None)
                             for i, cell in enumerate(cells)]
    n = len(rows)
    return dict(model=model, count=n, brier=fsum(x[0] for x in outcomes) / n,
                floored_log_loss=fsum(x[1] for x in outcomes) / n,
                clipped_labels=sum(x[2] for x in outcomes), reliability=reliability, unavailable_reason=None)


def _difference(left, right, pairs):
    a, b = pairs[left], pairs[right]
    if not a or not b:
        return dict(candidate=left, control=right, count=0, delta_brier=None, delta_log_loss=None)
    if [x[1] for x in a] != [x[1] for x in b]:
        raise ValueError("Comparison requires identical outcomes")
    deltas = [(score(lp, y), score(rp, z)) for (lp, y), (rp, z) in zip(a, b, strict=True)]
    return dict(candidate=left, control=right, count=len(deltas),
                delta_brier=fsum(x[0] - y[0] for x, y in deltas) / len(deltas),
                delta_log_loss=fsum(x[1] - y[1] for x, y in deltas) / len(deltas))


def horizon_report(book, review, horizon):
    given = [p for p in book.predictions if p.horizon == horizon]
    actuals = {m.forecast: m for m in review.matches if m.horizon == horizon}
    if len(actuals) != sum(m.horizon == horizon for m in review.matches):
        raise ValueError("Duplicate reviewed targets")
    warmup = control(book.closes, horizon)
    pairs = {m: [] for m in (*forecast.MODELS, *TRAINS)}
    counts = Counter()
    origins = []
    for p in given:
        if p.reason:
            counts[p.reason] += 1
            continue
        counts["issued"] += 1
        if p.origin <= forecast.WINDOW:
            raise ValueError("Test forecast overlaps control fitting")
        if p.due > review.through:
            counts["pending"] += 1
            continue
        match = actuals.pop(p.id, None)
        if match is None:
            counts["missing_target"] += 1
            continue
        if (match.origin != p.origin or match.due != p.due or match.horizon != p.horizon
                or tuple(e.model for e in p.estimates) != forecast.MODELS
                or p.estimates[1].variance != p.estimates[2].variance):
            raise ValueError("Mismatched frozen target or ablation")
        origins.append(p.origin)
        counts["scored"] += 1
        for estimate, recorded in zip(p.estimates, match.losses, strict=True):
            brier, *_ = score(estimate.probabilities, match.direction)
            if recorded.model != estimate.model or not isclose(recorded.brier, brier, rel_tol=0, abs_tol=1e-12):
                raise ValueError("Reconstructed score differs from reviewed Brier")
            pairs[estimate.model].append((estimate.probabilities, match.direction))
        pairs["uniform"].append(((1 / 3,) * 3, match.direction))
        if warmup["probabilities"] is not None:
            pairs["warmup_frequency"].append((warmup["probabilities"], match.direction))
    if actuals:
        raise ValueError("Reviewed targets absent from the frozen forecast set")
    # Greedy disjoint return windows give an overlap warning, not effective sample size.
    disjoint = 0
    next_origin = 0
    for origin in origins:
        if origin >= next_origin:
            disjoint += 1
            next_origin = origin + horizon

    comparisons = [(m, ref) for ref in TRAINS for m in forecast.MODELS]
    comparisons.extend((("ewma", "rolling"), ("drift", "ewma")))
    return dict(
        horizon=horizon, candidate_origins=len(given), chronological_control=warmup,
        issued=counts["issued"], pending=counts["pending"], missing_targets=counts["missing_target"],
        withheld={reason: counts[reason] for reason in ("warmup", "missing_close", "zero_variance", "outside_domain")},
        scored=counts["scored"], disjoint_return_windows=disjoint,
        arms=[summarize(m, pairs[m], warmup["unavailable_reason"] if m == "warmup_frequency" else None) for m in pairs],
        matched_deltas=[_difference(m, ref, pairs) for m, ref in comparisons],
    )


def audit(raw: bytes):
    """Recompute the original artifact first; ignore no integrity failures."""
    if len(raw) > MAX_EXPORT:
        raise ValueError("Oversized Spot Forecast export")
    item = forecasts.replay(raw)
    if item.review is None:
        raise ValueError("Expected a scored review export, not the frozen forecast book")
    body = dict(version=VERSION, source_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                forecast_source=item.book.source, reviewed_export_sha256=sha256(raw).hexdigest(),
                reviewed_export_id=item.id, forecast_book_id=item.review.book,
                classification="synthetic-chronological-probability-diagnostics", execution="disabled", signal="NO SIGNAL",
                cutoff=item.book.as_of.isoformat(), scored_through=item.review.through.isoformat(),
                class_order=list(forecast.DIRECTIONS), reliability_bins=BINS, log_floor=LOG_FLOOR,
                warmup_closes=forecast.WINDOW, minimum_complete_warmup_labels=MIN_COMPLETE_LABELS,
                horizons=[horizon_report(item.book, item.review, h) for h in forecast.HORIZONS],
                limitations=["One synthetic path with overlapping return windows; no inference or calibration claim.",
                             "Warmup-frequency control is fit once before model origins; no coefficients tuned on reviewed outcomes.",
                             "Matched losses are descriptive forecast diagnostics, not a trading advantage."])
    return dict(id=digest(dict(kind="monument_probability_quality_v1", body=body)), body=body)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path, help="Existing Monument Spot Forecast scored JSON review, not an unscored book")
    args = parser.parse_args(argv)
    try:
        with args.review.open("rb") as file:
            raw = file.read(MAX_EXPORT + 1)
        report = audit(raw)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
