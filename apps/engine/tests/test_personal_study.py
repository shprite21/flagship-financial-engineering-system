from copy import deepcopy
from datetime import date, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import numpy as np
import pytest

from personal_portfolio.study import forecast_study


def panel(n=84):
    days = [(date(2024, 1, 1)+timedelta(days=i)).isoformat() for i in range(n)]
    rng = np.random.default_rng(8)
    prices = np.exp(rng.normal(0, .01, (n, 2)).cumsum(axis=0))
    marks = {d: {"A": p[0], "B": p[1]} for d, p in zip(days, prices)}
    weights = {d: {"A": .3, "B": .5} for d in days}
    return days, marks, weights


def test_projected_estimators_and_paired_error_independent_matrix():
    days, marks, weights = panel()
    result = forecast_study(marks, weights, lookback=5)
    assert result["summary"]["observations"] == len(days)-6
    first = result["observations"][0]
    p = np.array([[marks[d]["A"], marks[d]["B"]] for d in days[:7]])
    r = p[1:]/p[:-1]-1
    s = np.cov(r[:5], rowvar=False, ddof=1)
    w = np.array([.3, .5])
    assert first["sample_variance"] == pytest.approx(w @ s @ w)
    assert first["shrinkage_variance"] == pytest.approx(w @ (.75*s+.25*np.diag(np.diag(s))) @ w)
    assert first["sample_loss"] == pytest.approx(((w @ r[5])**2 - w @ s @ w)**2, abs=1e-18)
    # Explicit Bartlett kernel across scored dates.
    delta = np.array([row["shrinkage_loss"]-row["sample_loss"] for row in result["observations"]])
    dist = abs(np.arange(len(delta))[:,None] - np.arange(len(delta))[None,:])
    kernel = np.maximum(0, 1 - dist/6)
    centered = delta-delta.mean()
    width = 1.959963984540054*np.sqrt(centered @ kernel @ centered)/len(delta)
    np.testing.assert_allclose(result["summary"]["ci95"], [delta.mean()-width, delta.mean()+width])


def test_freeze_universe_and_future_perturbation():
    days, marks, weights = panel()
    base = forecast_study(marks, weights, lookback=10)["observations"]
    variants = deepcopy(marks)
    changed = deepcopy(weights)
    new_trade = base[6]["outcome"]
    changed[new_trade] = {"B": 1}
    variants[new_trade]["B"] *= 1.3
    altered = forecast_study(variants, changed, lookback=10)["observations"]
    assert altered[:6] == base[:6]
    assert altered[6]["sample_variance"] == base[6]["sample_variance"]
    assert altered[6]["shrinkage_variance"] == base[6]["shrinkage_variance"]
    before = marks[base[6]["decision"]]
    target = sum(base[6]["frozen_weights"][a]*(variants[new_trade][a]/before[a]-1) for a in ["A", "B"])
    assert altered[6]["basket_return"] == pytest.approx(target)
    assert altered[7]["frozen_weights"] == {"B": 1}


def test_gaps_do_not_shorten_horizon_or_renormalize_observed_assets():
    days, marks, weights = panel(10)
    del marks[days[4]]
    del weights[days[8]]
    result = forecast_study(marks, weights, sessions=days, lookback=2)
    assert [r["outcome"] for r in result["observations"]] == [days[3], days[8]]
    assert result["exclusion_counts"] == {"Missing or invalid outcome mark": 1,
                                        "Missing or invalid common training mark": 3,
                                        "Missing dated closing weights": 1}
    assert result["unscored_forecasts"][0]["outcome"] == days[4]
    assert result["summary"]["ci95"] is None
    del marks[days[3]]["B"]
    result = forecast_study(marks, weights, sessions=days, lookback=2)
    assert result["exclusion_counts"]["Missing or invalid outcome mark"] == 1
    assert [r["outcome"] for r in result["observations"]] == [days[8]]


def test_flat_singular_and_bad_inputs():
    days, marks, weights = panel()
    marks = {d: {"A":1,"B":2} for d in days}
    result = forecast_study(marks, weights, lookback=3)
    assert result["summary"]["sample_mean_loss"] == result["summary"]["shrinkage_mean_loss"] == 0
    assert "Identical" in result["summary"]["conclusion"]
    weights[days[3]] = {"A":1.1}
    weights[days[4]] = {}
    result = forecast_study(marks, weights, lookback=3, end=days[5])
    assert result["summary"]["observations"] == 0
    assert result["exclusion_counts"] == {"Long-only, unlevered closing NAV weights required":1, "No risky holdings":1}
    with pytest.raises(ValueError, match="unique"):
        forecast_study(marks, weights, sessions=[days[0], days[0]])
    with pytest.raises(ValueError, match="Lookback"):
        forecast_study(marks, weights, lookback=1)


def test_example_replay_immutability_and_euler_overlap(tmp_path):
    path = Path(__file__).resolve().parents[3] / "research" / "personal-portfolio" / "reproduce.py"
    spec = spec_from_file_location("synthetic_study_runner", path)
    runner = module_from_spec(spec)
    spec.loader.exec_module(runner)
    example = tmp_path / "example"
    runner.create(example)
    runner.verify(example / "manifest.json")
    with pytest.raises(FileExistsError):
        runner.create(example)
    (example / "paired-losses.csv").write_bytes(b"tampered fixture")
    with pytest.raises(ValueError, match="Reproduction mismatch"):
        runner.verify(example / "manifest.json")
    inputs = runner.fixture()
    info = runner.thematic_example(inputs)
    assert sum(info["contributions"].values()) == pytest.approx(info["annual_volatility"])
    last = inputs["business_dates"][-1]
    weights = inputs["weights"][last]
    # Broad fund alone matches each of the three ETF underlyings up to its own amounts.
    expected_matched = weights["Broad equity fund"] * (.18+.12+.16)
    assert info["duplicated_share_nav"] == pytest.approx(expected_matched)
    assert info["duplicated_share_thematic"] == pytest.approx(expected_matched/(weights["Theme A ETF"]+weights["Theme B ETF"]))
