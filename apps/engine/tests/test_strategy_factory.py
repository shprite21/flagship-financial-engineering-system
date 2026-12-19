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



def test_spawned_workers_match_serial_receipts_and_resume(tmp_path):
    grid = factory.Grid(strategies=("moving_average_trend", "rsi_reversal"), lookbacks=(20, 22))
    serial, parallel = Store(tmp_path / "serial"), Store(tmp_path / "parallel")
    key = factory.register(serial, grid)["campaign"]
    assert factory.register(parallel, grid)["campaign"] == key
    serial_run = factory.run(serial, key, limit=4)
    first = factory.run(parallel, key, limit=3, workers=2)
    later = factory.run(parallel, key, limit=1, workers=2)
    assert serial_run["computed_now"] == 4 and first["computed_now"] == 3 and later["computed_now"] == 1
    assert first["stop"] == "trial_limit" and later["remaining"] == 0
    assert factory.status(serial, key, include_results=True) == factory.status(parallel, key, include_results=True)
    assert factory.leaderboard(serial, key) == factory.leaderboard(parallel, key)
    assert factory.run(parallel, key, workers=2)["attempts_now"] == 0


def test_profile_lock_and_worker_admission(tmp_path):
    store = Store(tmp_path)
    key = factory.register(store, factory.Grid(strategies=("atr_breakout",), lookbacks=(20,)))["campaign"]
    for invalid in (0, 7, True):
        with pytest.raises(ValueError, match="workers"):
            factory.run(store, key, workers=invalid)
    with factory.profile_runner(store):
        with pytest.raises(ValueError, match="already owns"):
            factory.run(store, key, workers=2)
    assert factory.run(store, key, workers=2, seconds=1e-12)["stop"] == "time_budget"
    assert factory.run(store, key, workers=2, cancelled=lambda: True)["stop"] == "cancelled"


def test_leaderboard_groups_paths_and_excludes_inactive_candidates(tmp_path, monkeypatch):
    store = Store(tmp_path)
    grid = factory.Grid(strategies=("rsi_reversal",), lookbacks=(5, 10, 15, 20, 25))
    key = factory.register(store, grid)["campaign"]

    def measure(row):
        j = row["lookback"]
        if j == 25:
            raise ValueError("unit-test failure")
        # Isolated ranking fixture, not a measured strategy result.
        base = .1 if j in (5, 10) else .2
        stress = .06 if j in (5, 10) else -.2
        return {
            "base": dict(net_metrics={"total_return": base}, turnover_sessions=0 if j == 20 else 1,
                         observations=468, turnover_sum=1, daily_net_returns_hash="a" if j in (5, 10) else "b"),
            "double_cost": dict(net_metrics={"total_return": stress}, turnover_sessions=0 if j == 20 else 1,
                                observations=468, turnover_sum=1, daily_net_returns_hash="c" if j in (5, 10) else "d"),
        }

    monkeypatch.setattr(factory, "evaluator", lambda _: measure)
    run = factory.run(store, key, limit=5)
    assert run["registered"] == 5 and run["attempts_now"] == 5 and run["computed_now"] == 4 and run["failed"] == 1
    assert run["distinct_base_paths"] == run["distinct_double_cost_paths"] == run["distinct_paired_paths"] == 2
    assert run["duplicate_paired_paths"] == 2
    board = factory.leaderboard(store, key)
    assert board["validated_alpha"] is False and board["partial"] is False
    assert board["distinct_eligible_paths"] == 2 and board["excluded"]["no_turnover"] == 1
    one, two = board["rows"]
    assert (one["rank"], two["rank"]) == (1, 2)
    assert one["double_cost_net_return"] == .06 and two["double_cost_net_return"] == -.2
    assert len(one["equivalent_candidate_ids"]) == 2 and len(two["equivalent_candidate_ids"]) == 1
    with pytest.raises(ValueError, match="Leaderboard limit"):
        factory.leaderboard(store, key, limit=101)
