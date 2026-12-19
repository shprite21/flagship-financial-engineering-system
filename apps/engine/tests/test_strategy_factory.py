"""Adversarial and real-entry checks for registered synthetic strategy campaigns."""
import pytest
from pydantic import ValidationError

from evidence.storage import Store
from research import strategy_factory as factory


def test_dsl_is_canonical_deduplicated_and_bounded():
    grid = factory.Grid(strategies=("rsi_reversal", "atr_breakout", "rsi_reversal"),
                       lookbacks=(20, 5, 5), rebalances=("weekly", "daily"))
    normalized, rows, duplicates = factory.generate(grid)
    assert duplicates == 18 - 8
    assert len({row["id"] for row in rows}) == 8
    assert factory.generate(normalized)[1:] == (rows, 0)
    assert len(factory.generate(factory.preset("throughput"))[1]) == 1_008
    with pytest.raises(ValueError, match="1024"):
        factory.generate(factory.Grid(lookbacks=tuple(range(5, 37)), regimes=(True, False),
                                      rebalances=("daily", "weekly", "monthly")))
    for invalid in (dict(data_mode="yahoo"), dict(strategies=("code",)), dict(lookbacks=(True,)),
                    dict(commission_bps=0), dict(slippage_bps=51), dict(regimes=(1,))):
        with pytest.raises(ValidationError):
            factory.Grid(**invalid)


def test_reserved_suffix_cannot_change_registered_development(tmp_path, monkeypatch):
    grid = factory.Grid(strategies=("moving_average_trend",), lookbacks=(20,))
    actual = factory.make_demo_bundle
    store = Store(tmp_path)
    one = factory.register(store, grid)["campaign"]

    def future_changed():
        changed = actual()
        # Alter data values only after the frozen development window.
        changed.ohlcv["MSFT"].iloc[factory.DEVELOPMENT:] *= 7
        return changed

    monkeypatch.setattr(factory, "make_demo_bundle", future_changed)
    result = factory.register(store, grid)
    assert result["campaign"] == one
    assert factory.status(store, one, include_results=True)["plan"]["dataset"]["excluded_reserved_observations"] == 180


def test_real_campaign_costs_and_resume(tmp_path):
    store = Store(tmp_path)
    grid = factory.Grid(strategies=("moving_average_trend",), lookbacks=(20, 22))
    key = factory.register(store, grid)["campaign"]
    stopped = factory.run(store, key, cancelled=lambda: True)
    assert stopped["stop"] == "cancelled" and stopped["attempts_now"] == 0
    first = factory.run(store, key, limit=1)
    assert first["completed"] == first["computed_now"] == first["remaining"] == 1
    assert first["stop"] == "trial_limit"
    final = factory.run(store, key, limit=10)
    assert final["completed"] == 2 and final["computed_now"] == 1 and final["remaining"] == 0
    details = factory.status(store, key, include_results=True)
    assert details["execution"] == "disabled" and details["promotion"] == "not_authorized"
    for case in details["results"]:
        base, stress = case["metrics"]["base"], case["metrics"]["double_cost"]
        assert base["observations"] == stress["observations"] == factory.DEVELOPMENT-factory.WARMUP
        assert base["turnover_sessions"] > 0
        assert 0 < base["commission_and_borrow_return_drag_sum"] < stress["commission_and_borrow_return_drag_sum"]
        assert 0 < base["slippage_return_drag_sum"] < stress["slippage_return_drag_sum"]
        assert stress["net_metrics"]["total_return"] < base["net_metrics"]["total_return"]
        assert stress["daily_net_returns_hash"] != base["daily_net_returns_hash"]
    again = factory.run(store, key)
    assert again["attempts_now"] == 0
    assert factory.status(store, key, include_results=True) == details


def test_admission_limit_old_runtime_and_retained_failure(tmp_path, monkeypatch):
    store = Store(tmp_path)
    key = factory.register(store, factory.Grid(strategies=("rsi_reversal",), lookbacks=(14,)))["campaign"]
    for limit, seconds in ((0, 10.), (1025, 10.), (1, 601.), (1, float("nan"))):
        with pytest.raises(ValueError):
            factory.run(store, key, limit, seconds)
    timed = factory.run(store, key, limit=1, seconds=1e-12)
    assert timed["stop"] == "time_budget" and timed["attempts_now"] == 0
    with monkeypatch.context() as modified:
        modified.setattr(factory, "identity", lambda: {"not": "registered"})
        with pytest.raises(ValueError, match="changed"):
            factory.run(store, key)

    def expected_failure(_):
        raise ValueError("Expected unscorable test candidate")

    monkeypatch.setattr(factory, "evaluator", lambda _: expected_failure)
    receipt = factory.run(store, key)
    assert receipt["failed"] == 1 and receipt["remaining"] == 0
    assert factory.run(store, key)["attempts_now"] == 0
    assert factory.status(store, key, include_results=True)["results"][0]["failure"] == "ValueError"
