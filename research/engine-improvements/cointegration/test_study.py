"""Invariants for the prospective cointegration challenger."""
import csv
from datetime import date, timedelta
import json
import subprocess
import sys

import numpy as np
import pytest

import study


def weekdays(first, count):
    result = []
    while len(result) < count:
        if first.weekday() < 5:
            result.append(first.isoformat())
        first += timedelta(days=1)
    return result


def panel(path, days, prices):
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", *study.ASSETS])
        w.writerows([day, *row] for day, row in zip(days, prices, strict=True))
    return path


def design(tmp_path):
    days = weekdays(date(2025, 2, 1), 580)
    values = np.ones((580, 6))*100
    development = panel(tmp_path/"development.csv", days[:504], values[:504])
    holdout = panel(tmp_path/"holdout.csv", days[504:], values[504:])
    calendar = tmp_path/"calendar.json"
    calendar.write_text(json.dumps(days[504:]))
    return development, holdout, calendar


def test_holm_rejects_nominal_false_positives():
    assert study.holm([.02, .001, .04]) == pytest.approx([.04, .003, .04])
    assert study.holm([.04, .045, 1.]) == pytest.approx([.12, .12, 1.])


def test_cash_is_a_result_and_freeze_rejects_leakage(tmp_path):
    dev, hold, calendar = design(tmp_path)
    frozen = tmp_path/"frozen.json"
    artifact = study.freeze(dev, calendar, "fixture generated in test", "synthetic")
    assert artifact["candidate"] is None
    assert len(artifact["screens"]) == 3 and all(r["rejected"] for r in artifact["screens"])
    frozen.write_bytes(study.encoded(artifact))
    registered = study.digest(frozen.read_bytes())
    result = study.score(frozen, registered, dev, hold)
    assert result["status"] == "cash: no eligible candidate"
    assert result["candidate_net_return"] == 0 and result["trades"] == 0
    with pytest.raises(ValueError, match="registered digest"):
        study.score(frozen, "0"*64, dev, hold)
    dates, prices, _ = study.read_panel(hold)
    incomplete = panel(tmp_path/"cut.csv", dates[1:], prices[1:])
    with pytest.raises(ValueError, match="complete"):
        study.score(frozen, registered, dev, incomplete)
    with pytest.raises(ValueError, match="post-development"):
        calendar.write_text(json.dumps([artifact["development_last"], *dates]))
        study.freeze(dev, calendar, "bad", "synthetic")


def test_holdout_scoring_never_calls_training(tmp_path, monkeypatch):
    dev, hold, calendar = design(tmp_path)
    artifact = study.freeze(dev, calendar, "fixture local input", "synthetic")
    artifact["candidate"] = dict(pair=list(study.PAIRS[0]), weights=[.5,-.5],
                                 params=study.BASELINE, trial=0, selection_score=.01)
    artifact["screens"][0]["rejected"] = []
    frozen = tmp_path/"frozen.json"
    frozen.write_bytes(study.encoded(artifact))
    forbidden = lambda *_: pytest.fail("holdout must not retrain")
    monkeypatch.setattr(study, "select", forbidden)
    monkeypatch.setattr(study, "estimate", forbidden)
    result = study.score(frozen, study.digest(frozen.read_bytes()), dev, hold)
    assert result["classification"] == "synthetic"
    for leg in result["comparisons"].values():
        assert leg["optimized"] == leg["fixed"]
        assert leg["mean_daily_optimized_minus_cash_ci95"] is None


def synthetic_prices(n):
    rng = np.random.default_rng(3091)
    x = np.log(100)+np.cumsum(rng.normal(0, .014, n))
    residual = np.zeros(n)
    for i, innovation in enumerate(rng.normal(0, .03, n-1), 1):
        residual[i] = .86*residual[i-1] + innovation
    return np.column_stack((np.exp(x+residual), np.exp(x), np.ones((n, 4))*100))


def test_deterministic_nested_selection_retains_all_trials_and_rejections():
    n = study.FORMATION + study.VALIDATION
    days = weekdays(date(2025, 2, 1), n)
    a, rows = study.select(synthetic_prices(n), days)
    assert not rows[0]["rejected"], rows[0].get("rejected")
    assert len(rows[0]["trials"]) == study.TRIALS
    assert all(r["rejected"] and not r["trials"] for r in rows[1:])
    assert a["pair"] == list(study.PAIRS[0])
    assert a["selection_score"] > 0


def test_matched_book_next_close_and_borrow_cost():
    index = np.arange(100)
    # A shared price trend plus repeated transient jumps in one share class.
    base = 100 + index*.05
    premiums = np.where(index % 13 == 4, 1.15, np.where(index % 13 == 5, 1.1, 1.))
    prices = np.column_stack((base*premiums, base))
    dates = weekdays(date(2027, 1, 1), len(prices))
    x = study.account(prices, dates, study.PAIRS[0], 25, [.5,-.5], study.BASELINE, study.COSTS["base"])
    assert x["metrics"]["completed_episodes"] > 0
    assert x["metrics"]["commission"] > 0 and x["metrics"]["borrow"] > 0
    assert x["metrics"]["flat_at_end"]
    for row in x["trades"]:
        i = dates.index(row["date"])
        assert row["signal_date"] == dates[i-1]
        assert type(row["quantity"]) is int
    assert x["equity"][0]["equity"] == x["configuration"]["initial_cash"]
    assert sum(row["spread"] for row in x["attribution"]) == pytest.approx(x["metrics"]["net_pnl"])

def test_cli_synthetic_freeze_then_score(tmp_path):
    count = study.FORMATION + study.VALIDATION
    days = weekdays(date(2025, 2, 1), count+60)
    prices = synthetic_prices(count+60)
    dev = panel(tmp_path/"dev.csv", days[:count], prices[:count])
    hold = panel(tmp_path/"hold.csv", days[count:], prices[count:])
    calendar = tmp_path/"calendar.json"
    calendar.write_text(json.dumps(days[count:]))
    frozen = tmp_path/"frozen.json"
    scored = tmp_path/"scored.json"
    cli = [sys.executable, "-B", study.__file__]
    registered = json.loads(subprocess.check_output([
        *cli, "freeze", "--development", str(dev), "--calendar", str(calendar),
        "--classification", "synthetic", "--source", "seeded test fixture",
        "--output", str(frozen),
    ], text=True))
    response = json.loads(subprocess.check_output([
        *cli, "score", "--freeze", str(frozen), "--registered-digest", registered["sha256"],
        "--development", str(dev), "--holdout", str(hold), "--output", str(scored),
    ], text=True))
    document = json.loads(scored.read_bytes())
    assert response["sha256"] == study.digest(scored.read_bytes())
    assert document["holdout_first"] == days[count]
    assert document["holdout_last"] == days[-1]
    assert document["classification"] == "synthetic"
    assert document["candidate"]["pair"] == list(study.PAIRS[0])
    assert set(document["comparisons"]) == set(study.COSTS)
    assert document["comparisons"]["base"]["optimized"]["metrics"]["observations"] == 60
