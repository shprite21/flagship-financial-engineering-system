from datetime import timedelta
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys

import pytest

from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical
from monument import decisions as d, paper_rehearsal as p, position_rehearsal as m, snapshots, tape


@pytest.fixture(scope="module")
def captures(tmp_path_factory):
    store = Store(tmp_path_factory.mktemp("positions"))
    anchor = snapshots.publish(store, SyntheticChain(), "weekly", "fresh")
    contract = next(x.instrument.contract for x in anchor.chain.legs
                    if x.instrument.strike == 25000 and x.instrument.side == "CE")
    frame = tape.create(store, tape.Request(anchor=anchor.id, contract=contract, latency="regular"))
    verified = tape.verified(tape.export(store, frame.id))
    issue = d.create(store, d.Request(tape=frame.id, minute=30))
    ask = Decimal(str(issue.issue.legs[0].quote.ask))
    registration = p.register(issue, "CE", 10_000_000, 10_000_000, float(ask+10))
    return issue, registration, verified


def set_up(captures, **policy):
    issue, registration, _ = captures
    plan = m.freeze(registration, issue, m.Policy(hard_stop_ticks=5, **policy))
    original = issue.issue.legs[0].quote
    ask = Decimal(str(original.ask))
    tick = d.tick_of(issue.issue.terms.legs[0])

    def quote(second, displacement, sequence):
        clock = issue.issue.cutoff + timedelta(seconds=second)
        bid = ask + tick*displacement
        return original.model_copy(update={"event": clock, "received": clock, "sequence": sequence,
                                            "bid": float(bid), "ask": float(bid+2*tick),
                                            "last": None, "traded": None})

    initial = quote(1, -2, 1000)

    def run(quotes=(), through=12):
        end = issue.issue.cutoff + timedelta(seconds=through)
        return m.apply_policy(plan, ((initial, *quotes), ()), end)

    return plan, quote, run


def test_hard_stop_is_a_request_then_later_bid_can_gap_through(captures):
    plan, quote, run = set_up(captures)
    trigger = quote(2, -6, 1001)
    early = quote(2.125, -7, 1002)
    gap = quote(3, -25, 1003)
    result = run((trigger, early, gap))
    assert result["exit_intent"]["tag"] == result["completed_exit_tag"] == "HARD_SL"
    entry, exit_ = result["ledger"]["events"]
    assert exit_["quote_sequence"] == gap.sequence
    assert exit_["premium"] == gap.bid
    quantity = result["option_units"]
    assert result["ledger"]["realized_pnl_paise"] == (
        p.paise(gap.bid, quantity)-p.paise(entry["premium"],quantity)-2*d.FEE_PAISE)
    assert result["ledger"]["open_lots"] == 0


def test_late_receipt_does_not_make_a_pre_intent_book_executable(captures):
    _, quote, run = set_up(captures)
    trigger = quote(2, -6, 1001)
    late_old_book = quote(2.75, -100, 1002).model_copy(
        update={"event": trigger.event - timedelta(milliseconds=10)})
    valid = quote(3, -17, 1003)
    result = run((trigger, late_old_book, valid))
    assert result["ledger"]["events"][-1]["quote_sequence"] == valid.sequence
    assert result["observations"][1]["quote_rejections"] == ()


def test_trailing_only_tightens_and_no_future_high_can_rewrite_history(captures):
    _, quote, run = set_up(captures, trail_activation_ticks=8, trail_distance_ticks=4)
    high, fall, low, future = (quote(2, 10, 1001), quote(3, 5, 1002), quote(4, 1, 1003),
                               quote(8, 20, 1004))
    early = run((high, fall), through=3)
    perturbed = run((high, fall, low, future), through=3)
    assert early == perturbed and early["ledger"]["status"] == "exit_pending"
    assert early["exit_intent"]["tag"] == "TRAILING_SL"
    changes = [x for x in early["transitions"] if x["action"] == "tighten-stop"]
    assert len(changes) == 1 and changes[0]["stop_ticks"] > changes[0]["previous_ticks"]
    assert early["observations"][0]["stop_ticks_before"] == changes[0]["previous_ticks"]
    final = run((high, fall, low, future))
    assert final["ledger"]["events"][-1]["quote_sequence"] == low.sequence
    assert final["completed_exit_tag"] == "TRAILING_SL"


def test_break_even_waits_for_round_trip_fees(captures):
    _, quote, run = set_up(captures, breakeven_activation_ticks=1)
    result = run((quote(2, 5, 1001), quote(3, 16, 1002), quote(4, 14, 1003), quote(5, 12, 1004)))
    assert result["fee_break_even_ticks"] == 16
    changes = [x for x in result["transitions"] if x["action"] == "tighten-stop"]
    assert changes[0]["quote_sequence"] == 1002
    assert result["completed_exit_tag"] == "BREAKEVEN_EXIT"
    assert result["ledger"]["realized_pnl_paise"] < 0  # a break-even level is not a guaranteed fill


@pytest.mark.parametrize(("policy", "tag", "due", "market_move"), (
    ({"risk_exit_second":3,"squareoff_second":3,"max_hold_seconds":2}, "RISK_EXIT",
     {"AUTO_SQUARE_OFF","HARD_SL","TIME_EXIT"}, -10),
    ({"max_hold_seconds":2,"target_ticks":3}, "TIME_EXIT", {"TARGET_1"}, 10),
    ({"invalidation_second":3,"target_ticks":3}, "FORECAST_INVALIDATION", {"TARGET_1"}, 10),
))
def test_predeclared_priority_at_same_known_time(captures, policy, tag, due, market_move):
    _, quote, run = set_up(captures, **policy)
    result = run((quote(3, market_move, 1001), quote(4, market_move, 1002)))
    assert result["completed_exit_tag"] == tag
    assert set(result["exit_intent"]["other_due"]) == due
    assert result["ledger"]["events"][-1]["quote_sequence"] == 1002


def test_missing_outage_bid_never_closes_and_leaves_fee_reserve(captures):
    _, quote, run = set_up(captures, max_hold_seconds=31, bid_outage_start_second=31, bid_outage_seconds=90)
    result = run((quote(30, 0, 1001), quote(32, -6, 1002), quote(35, -9, 1003)), through=36)
    b = result["ledger"]
    assert b["status"] == "exit_pending" and result["exit_intent"]["tag"] == "TIME_EXIT"
    assert b["realized_pnl_paise"] is result["unrealized_net_paise"] is None
    assert b["reserved_paise"] == d.FEE_PAISE and b["open_lots"] == 1 and len(b["events"]) == 1
    assert all(row["quote_rejections"] for row in result["observations"][-2:])


def test_pre_entry_risk_timer_can_prevent_all_fill(captures):
    _, _, run = set_up(captures, risk_exit_second=1)
    status = run()["ledger"]
    assert status["status"] == "entry_blocked" and status["events"] == [] and status["open_lots"] == 0
    assert status["realized_pnl_paise"] == status["reserved_paise"] == 0


def test_real_cli_exact_replay_and_immutable_store(captures, tmp_path):
    issue, registration, scenario = captures
    paths = [tmp_path/name for name in ("issue.json","reg.json","tape.json","policy.json","plan.json","result.json")]
    i, r, t, q, plan, export = paths
    for file, model in ((i,issue),(r,registration),(t,scenario)):
        file.write_bytes(canonical(model.model_dump(mode="json")).encode())
    q.write_bytes(b'{"hard_stop_ticks":100,"max_hold_seconds":20}')
    engine = Path(m.__file__).resolve().parents[1]

    def cli(*args):
        return subprocess.check_output([sys.executable,"-B","-m","monument.position_rehearsal",*map(str,args)],cwd=engine)

    plan.write_bytes(cli("plan",r,i,q))
    export.write_bytes(cli("run",plan,t,"--through-seconds",100,"--archive-root",tmp_path/"archive"))
    expected = json.loads(export.read_bytes())
    assert expected["body"]["execution"] == "disabled"
    result = expected["body"]["result"]
    assert result["completed_exit_tag"] == "TIME_EXIT" and len(result["ledger"]["events"]) == 2
    assert Store(tmp_path/"archive").get(expected["id"],m.KIND) == expected["body"]
    assert json.loads(cli("verify",export,t))["verified"]
    assert cli("run",plan,t,"--through-seconds",100) == export.read_bytes()
