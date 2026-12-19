"""Causal entropy stoplight; synthetic research only, never an order gate."""
from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
from math import fsum, isfinite, log, sqrt
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .regimes import features as market_features

Status = Literal["green", "yellow", "red"]
ELIGIBILITY: dict[Status, str] = {
    "green": "other_research_checks_required",
    "yellow": "defer_for_review",
    "red": "ineligible",
}
BINS = ("deep_negative", "negative", "near_zero", "positive", "deep_positive")
SCALE_FLOOR = 1e-8
PERCENTILE_SPAN_FLOOR = 1e-12
SECTION = "Entropy stoplight"


class EntropyRegimeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_default=True)
    scenario: Literal["changing_distribution", "stationary", "missing_close"] = "changing_distribution"
    seed: int = Field(821, ge=0, le=2**32-1)
    observations: int = Field(540, ge=40, le=1500)
    normalization_window: int = Field(20, ge=5, le=90)
    entropy_window: int = Field(24, ge=8, le=126)
    smoothing: int = Field(8, ge=1, le=40)
    reference_window: int = Field(100, ge=40, le=300)
    green_enter_percentile: float = Field(.25, gt=0, lt=1)
    green_exit_percentile: float = Field(.40, gt=0, lt=1)
    red_exit_percentile: float = Field(.60, gt=0, lt=1)
    red_enter_percentile: float = Field(.75, gt=0, lt=1)
    confirmations: int = Field(2, ge=1, le=10)

    @model_validator(mode="after")
    def validate_percentiles(self):
        if not (self.green_enter_percentile < self.green_exit_percentile
                < self.red_exit_percentile < self.red_enter_percentile):
            raise ValueError("Percentiles must increase: green enter, green exit, red exit, red enter")
        return self


@dataclass(frozen=True)
class Point:
    date: str
    value: float | None
    initial_close: bool = False


@dataclass(frozen=True)
class Thresholds:
    green_enter: float
    green_exit: float
    red_exit: float
    red_enter: float

    @classmethod
    def from_reference(cls, reference, cfg):
        q = np.quantile(reference, [cfg.green_enter_percentile, cfg.green_exit_percentile,
                                    cfg.red_exit_percentile, cfg.red_enter_percentile], method="linear")
        return cls(*(float(v) for v in q))

    def propose(self, current: Status, score: float) -> Status:
        if self.red_enter - self.green_enter <= PERCENTILE_SPAN_FLOOR:
            return "yellow"
        if score < self.green_enter or (current == "green" and score < self.green_exit):
            return "green"
        if score > self.red_enter or (current == "red" and score > self.red_exit):
            return "red"
        return "yellow"


@dataclass
class Stoplight:
    status: Status = "yellow"
    pending: Status | None = None
    streak: int = 0

    def step(self, proposed: Status, required: int) -> tuple[int, bool]:
        if proposed == self.status:
            self.pending, self.streak = None, 0
            return 0, False
        if proposed != self.pending:
            self.pending, self.streak = proposed, 1
        else:
            self.streak += 1
        count = self.streak
        if count < required:
            return count, False
        self.status, self.pending, self.streak = proposed, None, 0
        return count, True


def state_bin(z: float) -> int:
    # Both boundary ties stay in the inner bin for exact sign symmetry.
    if z < -1.5:
        return 0
    if z < -.5:
        return 1
    if z <= .5:
        return 2
    if z <= 1.5:
        return 3
    return 4


def normalized_shannon(counts: tuple[int, ...]) -> float:
    """Shannon entropy normalized by a fixed alphabet; absent states stay in denominator."""
    if len(counts) != len(BINS) or any(not isinstance(n, int) or n < 0 for n in counts):
        raise ValueError("Expected five nonnegative integer state counts")
    total = sum(counts)
    if total == 0:
        raise ValueError("Entropy requires at least one state observation")
    probabilities = [n / total for n in counts if n]
    return min(1., max(0., -fsum(p * log(p) for p in probabilities) / log(len(BINS))))


def classify(points: tuple[Point, ...], cfg: EntropyRegimeConfig, cancel=lambda: False):
    """Use only observed data; missing expected points invalidate the entire active context."""
    scale_history: deque[float] = deque(maxlen=cfg.normalization_window)
    state_history: deque[int] = deque(maxlen=cfg.entropy_window)
    smoothing_history: deque[float] = deque(maxlen=cfg.smoothing)
    reference: deque[Point] = deque(maxlen=cfg.reference_window)
    light = Stoplight()
    rows = []
    previous = None
    for point in points:
        if cancel():
            raise InterruptedError()
        if previous is not None and point.date <= previous:
            raise ValueError("Observations must have unique increasing dates")
        previous = point.date
        row = dict(date=point.date, market_log_return=point.value, normalization_rms=None,
                   state_bin=None, state_counts=None, raw_entropy=None, smoothed_entropy=None,
                   green_enter=None, green_exit=None, red_exit=None, red_enter=None,
                   reference_count=len(reference), reference_first=None, reference_last=None,
                   proposed=None, confirmations=0, transitioned=False,
                   status="warming", eligibility="unavailable", reason="normalization_window")
        rows.append(row)
        r = point.value
        if r is None:
            scale_history.clear()
            state_history.clear()
            smoothing_history.clear()
            reference.clear()
            light = Stoplight()
            if point.initial_close and len(rows) == 1:
                row["reason"] = "initial_close_no_return"
            else:
                row.update(status="unavailable", reason="missing_return", reference_count=0)
            continue
        if not isfinite(r) or abs(r) > 1.0:
            raise ValueError("A synthetic log return must be finite and between -1 and 1")
        n = len(scale_history)
        # Compute before appending this observation. A new jump cannot expand
        # its own denominator and choose a quieter state bin.
        rms = sqrt(fsum(x*x for x in scale_history) / n) if n == cfg.normalization_window else None
        scale_history.append(r)
        if rms is None:
            continue
        row["normalization_rms"] = rms
        if rms <= SCALE_FLOOR:
            # Keep the normalization deque so it can recover on fresh variation;
            # erase old thresholds and classification rather than forward fill.
            state_history.clear()
            smoothing_history.clear()
            reference.clear()
            light = Stoplight()
            row.update(status="unavailable", reason="degenerate_prior_scale", reference_count=0)
            continue
        state = state_bin(r / rms)
        state_history.append(state)
        row.update(state_bin=BINS[state], reason="state_window")
        if len(state_history) < cfg.entropy_window:
            continue
        tally = Counter(state_history)
        counts = tuple(tally[i] for i in range(len(BINS)))
        raw = normalized_shannon(counts)
        row.update(state_counts=counts, raw_entropy=raw, reason="smoothing_window")
        smoothing_history.append(raw)
        if len(smoothing_history) < cfg.smoothing:
            continue
        score = fsum(smoothing_history) / cfg.smoothing
        row.update(smoothed_entropy=score, reason="reference_window")
        if reference:
            row.update(reference_first=reference[0].date, reference_last=reference[-1].date)
        if len(reference) == cfg.reference_window:
            levels = Thresholds.from_reference([p.value for p in reference], cfg)
            proposed = levels.propose(light.status, score)
            count, transitioned = light.step(proposed, cfg.confirmations)
            reason = ("tied_reference" if levels.red_enter - levels.green_enter <= PERCENTILE_SPAN_FLOOR
                      else "confirmed" if transitioned else "awaiting_confirmation" if count else "within_state_band")
            # Pending calls can inform review but never grant eligibility until confirmed.
            # If currently green and risk is rising, deny PROVISIONAL green immediately.
            allowed = ELIGIBILITY[light.status]
            if light.status == "green" and proposed != "green":
                allowed = "defer_for_review"
            row.update(green_enter=levels.green_enter, green_exit=levels.green_exit,
                       red_exit=levels.red_exit, red_enter=levels.red_enter,
                       status=light.status, eligibility=allowed, proposed=proposed,
                       confirmations=count, transitioned=transitioned, reason=reason)
        reference.append(Point(point.date, score))
    return rows


def synthetic_points(cfg):
    """Use the same equal-weight mean log-return observable as FES's HMM."""
    rng = np.random.default_rng(cfg.seed)
    n = cfg.observations
    common = rng.standard_normal(n)
    epoch = np.arange(n) * 6 // n
    if cfg.scenario != "stationary":
        # Alternate diffuse and concentrated state occupancy. Scale changes
        # are intentionally synthetic, not a fitted or predicted price regime.
        common *= np.array([.008, .008, .00009, .032, .001, .008])[epoch]
        common[(epoch == 2) & (np.arange(n) % 10 != 0)] *= .05
        common[(epoch == 2) & (np.arange(n) % 10 == 0)] *= 400
    else:
        common *= .008
    deviations = rng.normal(0., .001, size=(n, 2))
    # Add offsetting synthetic sleeves; the equal-weight log-return observable
    # preserves the common return but not an invented direction prediction.
    prices = 100. * np.exp(np.cumsum(common[:, None], axis=0) + deviations - deviations.mean(axis=1, keepdims=True))
    if cfg.scenario == "missing_close":
        prices[n // 2, :] = np.nan
    daily_returns = market_features(prices)["daily_return"].to_numpy()
    dates = pd.bdate_range("2000-01-03", periods=n).strftime("%Y-%m-%d")
    return tuple(Point(date, float(v) if isfinite(v) else None, initial_close=i == 0)
                 for i, (date, v) in enumerate(zip(dates, daily_returns)))


def entropy_regime(cfg, cancel=lambda: False, progress=lambda *_: None):
    if cancel():
        raise InterruptedError()
    rows = classify(synthetic_points(cfg), cfg, cancel)
    tally = Counter(row["status"] for row in rows)
    last = rows[-1]
    progress(1, 1)
    return dict(name="SYNTHETIC · Adaptive entropy stoplight", synthetic=True, execution="disabled",
                source=dict(synthetic=True, scenario=cfg.scenario, seed=cfg.seed, calendar="weekday labels"),
                protocol="causal-entropy-stoplight-v1",
                results={SECTION: dict(metrics=dict(last_date=last["date"], latest_status=last["status"],
                                                     latest_eligibility=last["eligibility"],
                                                     latest_reason=last["reason"], green=tally["green"],
                                                     yellow=tally["yellow"], red=tally["red"],
                                                     warming=tally["warming"], unavailable=tally["unavailable"]),
                                       observations=rows)},
                charts=[dict(section=SECTION, table="observations", x="date",
                             keys=["smoothed_entropy", "green_enter", "green_exit", "red_exit", "red_enter"],
                             label="Normalized Shannon entropy and strictly prior cutoffs")],
                limitations=[
                    "The five states bin the HMM's equal-weight market log return divided by its prior rolling RMS. "
                    "This is dispersion of observed state occupancy, not HMM posterior uncertainty or a volatility forecast.",
                    "Previous-only thresholds exclude the assessed entropy. Missing or degenerate evidence clears the stoplight; "
                    "warming has no eligibility. The first scored color is yellow unless the confirmation rule is already satisfied.",
                    "Colors are research-only eligibility states, not a long/short signal, market forecast, or instruction to use capital.",
                    "Weekday labels and alternating synthetic blocks teach mechanics only. No real data coverage, profitability or "
                    "predictive edge is established. A low-entropy market can also be a strongly adverse trend.",
                ])
