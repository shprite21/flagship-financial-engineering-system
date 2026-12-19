"""Registered daily cash mechanism. No provider calls, protected holdouts or deployment writes."""
from dataclasses import replace
from pathlib import Path
import runpy

import numpy as np
import pandas as pd
import pytest

from paper.persistence import inputs, replay_daily
from research.persistence import ROSTER, registered_pipeline
from strategies.momentum.persistence import PersistentBlocks

STUDY = Path(__file__).resolve().parents[3] / "research/validation/nse-persistence"
tape = runpy.run_path(str(STUDY / "fixture.py"))["tape"]
check = runpy.run_path(str(STUDY / "control.py"))["check"]


@pytest.fixture(scope="module")
def runs():
    feed, sessions = tape()
    return feed, sessions, [replay_daily(feed, sessions, stress=stress) for stress in (False, True)]


@pytest.mark.parametrize("stress", [False, True])
def test_every_target_and_book_against_scalar(runs, stress):
    feed, _, cases = runs
    result, ledger = cases[int(stress)]
    proof = check(feed, result, ledger, stress)
    assert proof["target_cells"] == 2350 and proof["fills"] > 0
    pd.testing.assert_frame_equal(cases[0][0].weights, cases[1][0].weights, check_exact=True)
    assert cases[0][1]["account"]["fees"] < cases[1][1]["account"]["fees"]
    rows = ledger["history"]
    assert all(not d["intents"] for d in rows[:169])
    assert rows[169]["intents"] and not rows[169]["units"]
    assert rows[170]["units"][ROSTER[0]] == 15 and ROSTER[2] not in rows[170]["units"]
    assert rows[178]["units"][ROSTER[0]] == 2*rows[177]["units"][ROSTER[0]]
    assert rows[188]["locked"][ROSTER[1]] == rows[187]["units"][ROSTER[1]] > 0
    assert rows[-1]["units"][ROSTER[1]] == rows[188]["locked"][ROSTER[1]]
    assert rows[191]["receivables"] > 0 and rows[194]["receivables"] == 0
    assert not rows[-1]["intents"]
    assert all(o["status"] in ("expired", "cancelled", "filled") for o in ledger["account"]["orders"])


@pytest.mark.parametrize("count", [147, 148, 169, 170, 178, 188, 205, 234])
def test_prefixes_match_full_tape(runs, count):
    feed, sessions, cases = runs
    partial = feed.model_copy(update=dict(
        sessions=sessions[:count], bars=feed.bars[:10*count], generated_at=feed.bars[10*count-1].received_at,
        actions_complete_through=sessions[count-1].close,
        actions=[e for e in feed.actions if e.effective_at <= sessions[count-1].open]))
    bundle, *_ = inputs(partial, sessions[:count])
    result = registered_pipeline().decide(bundle)
    full = cases[0][0]
    pd.testing.assert_frame_equal(result.weights, full.weights.iloc[:count], check_exact=True)
    for key, feature in result.features.items():
        pd.testing.assert_frame_equal(feature, full.features[key].iloc[:count], check_exact=True)


def test_future_shocks_and_actions_cannot_rewrite_prior_fills(runs):
    feed, sessions, cases = runs
    altered = feed.model_copy(deep=True)
    altered.actions[1].amount = 2.
    for b in altered.bars[1880:]:
        b.open *= .3
        b.close *= .3
        b.low *= .3
        b.high *= .3
    _, ledger = replay_daily(altered, sessions)
    original = cases[0][1]
    assert ledger["history"][:188] == original["history"][:188]
    def fills(log):
        return [f for f in log["account"]["fills"] if f["market_at"] < sessions[188].open]
    assert fills(ledger) == fills(original)
    assert all(row["disposition"] == "drawdown_lock" and not row["intents"] for row in ledger["history"][188:])


def test_strict_blocks_skip_and_compounded_tie():
    prices = pd.DataFrame(100., index=range(148), columns=list("abcd"))
    prices.iloc[0:127:21] = np.array([
        [100, 102, 103, 104, 105, 105, 101],  # four wins and positive
        [100, 102, 103, 104, 105, 105, 100],  # exact total tie
        [100, 102, 103, 104, 104, 104, 101],  # only three
        [100, 102, 103, 104, 105, 106, 90],   # negative despite five
    ]).T
    prices.iloc[127:] = [.1, 1e6, 1e7, 1e8]
    result = PersistentBlocks(prices.columns).generate(prices)
    assert result.scores.iloc[:147].isna().all().all()
    assert result.scores.iloc[147].tolist() == [4, 4, 3, 5]
    assert result.weights.iloc[147].tolist() == [1, 0, 0, 0]


def test_current_close_affects_sizing_only_and_volatility_uses_prior_returns(runs):
    feed, sessions, cases = runs
    before = cases[0][0]
    bundle, *_ = inputs(feed, sessions)
    bundle.ohlcv[ROSTER[0]].iloc[169, 0] *= .5
    after = registered_pipeline().decide(bundle)
    name = PersistentBlocks.NAME
    pd.testing.assert_series_equal(before.signals[name].weights.iloc[169], after.signals[name].weights.iloc[169])
    assert before.weights.iloc[169, 0] > after.weights.iloc[169, 0] > 0
    assert before.features["risk"].scale.iat[169] == after.features["risk"].scale.iat[169]
    assert before.features["risk"].scale.iat[170] > after.features["risk"].scale.iat[170]


def test_single_active_cap_zero_risk_exit_and_flat_panel():
    feed, sessions = tape()
    for b in feed.bars:
        if b.symbol != ROSTER[0] or b.session >= sessions[171].date:
            b.open = b.close = b.low = b.high = 100.
    feed.actions = []
    last = feed.bars[1700].close
    for b in feed.bars[1710::10]:
        b.open = b.close = b.low = b.high = last
    result, ledger = replay_daily(feed, sessions)
    assert result.features["normalized"].iat[169, 0] == 1
    assert result.features["base"].iat[169, 0] == .2
    assert result.features["risk"].target_cash.min() >= .8
    assert ledger["history"][191]["units"][ROSTER[0]] > 0
    assert ledger["history"][192]["disposition"] == "risk_unavailable"
    assert ledger["history"][192]["intents"][0]["side"] == "SELL"
    assert not sum(ledger["history"][-1]["units"].values())
    bundle, *_ = inputs(feed, sessions)
    for frame in bundle.ohlcv.values():
        frame["Close"] = 100.
    flat = registered_pipeline().decide(bundle)
    assert (flat.weights == 0.).all().all()
    assert (flat.features["risk"].target_cash == 1.).all()


@pytest.mark.parametrize("fault", ["provider", "bar", "calendar", "out_of_order", "action", "receipt", "duplicate",
                                    "volume", "coverage", "basis", "universe", "nan", "future", "protocol"])
def test_unusable_inputs_stop_before_decision(fault):
    feed, sessions = tape()
    if fault == "provider":
        feed.provider = "fyers"
    elif fault == "bar":
        feed.bars.pop(600)
    elif fault == "calendar":
        sessions.pop(25)
        feed.sessions.pop(25)
        del feed.bars[250:260]
    elif fault == "out_of_order":
        feed.sessions.reverse()
    elif fault == "action":
        feed.actions[0].effective_at = sessions[177].close
    elif fault == "receipt":
        feed.bars[1690].received_at = sessions[170].open
    elif fault == "duplicate":
        feed.bars.append(feed.bars[0])
    elif fault == "volume":
        feed.bars[12].volume = .5
    elif fault == "coverage":
        feed.actions_complete_through = sessions[-2].close
    elif fault == "future":
        feed.generated_at = sessions[-1].close
    with pytest.raises(ValueError):
        bundle, *_ = inputs(feed, sessions)
        if fault == "basis":
            bundle.ohlcv[ROSTER[0]]["Adj Close"] = 25.
        elif fault == "universe":
            bundle.ohlcv.pop(ROSTER[-1])
        elif fault == "nan":
            bundle.ohlcv[ROSTER[2]].iloc[71, 0] = np.nan
        elif fault == "protocol":
            bundle.metadata["protocol"] = "0"*64
        registered_pipeline().decide(bundle)


def test_rule_cannot_fall_back_to_generic_sizing_or_alternate_costs(runs):
    feed, sessions, _ = runs
    bundle, *_ = inputs(feed, sessions)
    for key, value in (("portfolio_method", "signal"), ("portfolio_lookback", 62), ("regime_enabled", True),
                       ("backtest_config", replace(registered_pipeline().backtest_config, slippage_bps=1))):
        pipeline = registered_pipeline()
        setattr(pipeline, key, value)
        with pytest.raises(ValueError, match="settings changed"):
            pipeline.decide(bundle)
    with pytest.raises(ValueError):
        registered_pipeline(stress=1)
