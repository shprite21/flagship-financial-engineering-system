from decimal import Decimal

import pytest

from data.synthetic_chain import SyntheticChain
from evidence.storage import Store
from monument import decisions as d, paper_rehearsal as p, snapshots, tape


@pytest.fixture
def exports(tmp_path):
    store=Store(tmp_path)
    anchor=snapshots.publish(store,SyntheticChain(),"weekly","fresh")
    contract=next(x.instrument.contract for x in anchor.chain.legs if x.instrument.strike==25000 and x.instrument.side=="CE")
    t=tape.create(store,tape.Request(anchor=anchor.id,contract=contract,latency="regular"))
    issue=d.create(store,d.Request(tape=t.id,minute=30))
    review=d.review(store,issue.id,d.Reveal(tape=t.id))
    return issue,review


def test_one_lot_rehearsal_reconciles_both_quotes(exports):
    issue,review=exports
    leg=issue.issue.terms.legs[0]
    ask=issue.issue.legs[0].quote.ask
    limit=float(Decimal(str(ask))+Decimal(str(leg.instrument.tick))*200)
    r=p.register(issue,"CE",10_000_000,10_000_000,limit)
    packet=p.rehearse(r,review)
    b=packet["body"]
    assert b["status"]=="closed" and b["open_lots"]==0
    assert b["execution"]=="disabled" and b["signal"]=="NO SIGNAL"
    assert [e["type"] for e in b["events"]]==["paper-entry","paper-exit"]
    first,second=b["events"]
    assert first["previous"]==r.id and second["previous"]==first["event_id"]
    assert first["premium"]==review.review.outcomes[0].entry.ask
    assert second["premium"]==review.review.outcomes[0].exit.bid
    assert b["realized_pnl_paise"]==p.paise(review.review.outcomes[0].net_inr,1)
    assert packet==p.rehearse(r,review)


def test_late_registration_cash_limit_and_tamper(exports):
    issue,review=exports
    ask=issue.issue.legs[0].quote.ask
    with pytest.raises(ValueError,match="issue-only"):
        p.register(review,"CE",10_000_000,10_000_000,ask)
    with pytest.raises(ValueError,match="risk cap"):
        p.register(issue,"CE",100,100,ask)
    with pytest.raises(ValueError,match="on-tick"):
        p.register(issue,"CE",10_000_000,10_000_000,ask+.001)
    r=p.register(issue,"CE",10_000_000,10_000_000,ask)
    with pytest.raises(ValueError,match="differs"):
        p.rehearse(r.model_copy(update={"id":"1"*64}),review)


def test_no_exit_never_becomes_realized_pnl(exports):
    issue,review=exports
    orig=review.review
    entry=orig.outcomes[0].entry
    leg=issue.issue.terms.legs[0]
    limit=max(entry.ask,issue.issue.legs[0].quote.ask)
    r=p.register(issue,"CE",10_000_000,10_000_000,limit)
    received=tuple(q for q in orig.receipts[0] if q.received<issue.issue.horizon)
    only=d.score(issue.issue,(received,orig.receipts[1]))
    alternate=d.Package(id=d.key(d.REVIEW,only),issue=issue.issue,review=only)
    b=p.rehearse(r,alternate)["body"]
    assert b["status"]=="open_unpriced" and b["open_lots"]==1 and b["realized_pnl_paise"] is None
    assert len(b["events"])==1 and b["ending_cash_paise"]<r.body.starting_cash_paise


def make_drill(issue_package, scenario):
    ask = issue_package.issue.legs[0].quote.ask
    tick = issue_package.issue.terms.legs[0].instrument.tick
    limit = float(Decimal(str(ask)) + Decimal(str(tick)) * 200)
    registration = p.register(issue_package, "CE", 10_000_000, 10_000_000, limit)
    return p.plan_drill(registration, issue_package, scenario)


def test_baseline_pending_then_closed_has_one_quote_side_roundtrip(exports):
    issue, review = exports
    plan = make_drill(issue, "baseline")
    started = p.advance_drill(plan, "issue")
    queued = started["body"]
    assert queued["status"] == "entry_pending" and queued["events"] == []
    assert queued["reserved_paise"] == plan.body.registration.body.cost_reservation_paise
    assert queued["realized_pnl_paise"] is None
    # Issue stage is prohibited from consuming a completed review.
    with pytest.raises(ValueError, match="future review"):
        p.advance_drill(plan, "issue", review)

    entry = p.advance_drill(plan, "entry", review, resume=started)
    waiting = entry["body"]
    assert waiting["status"] == "exit_pending" and waiting["open_lots"] == 1
    assert waiting["previous_checkpoint"] == started["id"]
    assert waiting["realized_pnl_paise"] is None
    assert waiting["reserved_paise"] == d.FEE_PAISE
    assert len(waiting["events"]) == 1 and all(r["window"] == "entry" for r in waiting["receipts"])
    o = review.review.outcomes[0]
    q = d.cash_quantity(issue.issue.terms.legs[0])
    entry_cash = Decimal(str(o.entry.ask)) * q * 100 + d.FEE_PAISE
    assert waiting["ending_cash_paise"] == 10_000_000 - entry_cash
    assert waiting["gross_capital_at_risk_paise"] == entry_cash + d.FEE_PAISE

    terminal = p.advance_drill(plan, "exit", review, resume=entry)
    closed = terminal["body"]
    assert closed["status"] == "closed" and closed["open_lots"] == 0
    assert closed["previous_checkpoint"] == entry["id"]
    assert closed["events"][0] == waiting["events"][0]
    assert closed["events"][1]["quote_sequence"] == o.exit.sequence
    assert closed["realized_pnl_paise"] == (Decimal(str(o.exit.bid))-Decimal(str(o.entry.ask)))*q*100 - 2*d.FEE_PAISE
    assert closed["reserved_paise"] == closed["gross_capital_at_risk_paise"] == 0
    assert p.advance_drill(plan, "exit", review) == terminal
    assert p.advance_drill(plan, "exit", review, resume=terminal) == terminal


@pytest.mark.parametrize(("scenario", "rejection"), (
    ("exit_bid_lost", "incomplete_book"),
    ("exit_quote_stale", "stale_quote"),
))
def test_missing_or_stale_bid_leaves_one_unpriced_lot(exports, scenario, rejection):
    issue, review = exports
    plan = make_drill(issue, scenario)
    entry = p.advance_drill(plan, "entry", review)
    terminal = p.advance_drill(plan, "exit", review, resume=entry)["body"]
    assert terminal["status"] == "open_unpriced" and terminal["open_lots"] == 1
    assert terminal["realized_pnl_paise"] is None
    assert terminal["events"] == entry["body"]["events"]
    assert terminal["ending_cash_paise"] == entry["body"]["ending_cash_paise"]
    assert terminal["reserved_paise"] == d.FEE_PAISE
    assert terminal["gross_capital_at_risk_paise"] == entry["body"]["gross_capital_at_risk_paise"]
    exit_rows = [r for r in terminal["receipts"] if r["window"] == "exit"]
    assert exit_rows and not any(r["passes_book_checks"] for r in exit_rows)
    assert any(rejection in r["quote_rejections"] for r in exit_rows)
    if scenario == "exit_quote_stale":
        assert any(r["fault"] == "delayed_past_window" for r in exit_rows)


def test_bid_recovery_uses_first_valid_later_receipt_not_first_price(exports):
    issue, review = exports
    result = p.advance_drill(make_drill(issue, "exit_bid_recovers"), "exit", review)["body"]
    assert result["status"] == "closed"
    exits = [r for r in result["receipts"] if r["window"] == "exit"]
    assert len(exits) == 2 and not exits[0]["passes_book_checks"] and exits[1]["passes_book_checks"]
    assert result["events"][-1]["quote_sequence"] == exits[1]["sequence"]
    assert result["events"][-1]["quote_sequence"] != review.review.outcomes[0].exit.sequence


def test_entry_outage_expires_unfilled_and_releases_reserved_cash(exports):
    issue, review = exports
    plan = make_drill(issue, "entry_quote_lost")
    entry = p.advance_drill(plan, "entry", review)
    terminal = p.advance_drill(plan, "exit", review, resume=entry)["body"]
    assert terminal["status"] == entry["body"]["status"] == "entry_expired"
    assert terminal["events"] == [] and terminal["open_lots"] == 0
    assert terminal["ending_cash_paise"] == plan.body.registration.body.starting_cash_paise
    assert terminal["reserved_paise"] == terminal["realized_pnl_paise"] == 0
    assert all(r["fault"] == "entry_quote_lost" and not r["passes_book_checks"]
               for r in terminal["receipts"] if r["window"] == "entry")


def test_future_changes_cannot_change_entry_and_resume_rejects_revisions(exports):
    issue, review = exports
    plan = make_drill(issue, "baseline")
    first = p.advance_drill(plan, "entry", review)
    # This perturbation is wholly after the entry window: no exit data, but
    # exactly the same prior receipts. Recompute a canonical synthetic review.
    early_cutoff = issue.issue.cutoff + d.LATENCY + d.WINDOW
    rows = tuple(r for r in review.review.receipts[0] if r.received <= early_cutoff)
    no_exit = d.score(issue.issue, (rows, review.review.receipts[1]))
    alternate = d.Package(id=d.key(d.REVIEW,no_exit), issue=issue.issue, review=no_exit)
    assert p.advance_drill(plan, "entry", alternate) == first
    finished = p.advance_drill(plan, "exit", alternate, resume=first)
    assert finished["body"]["status"] == "open_unpriced"
    with pytest.raises(ValueError, match="Resume"):
        p.advance_drill(plan, "entry", review, resume=finished)

    rewrite = d.score(issue.issue, (review.review.receipts[0][1:], review.review.receipts[1]))
    late_revision = d.Package(id=d.key(d.REVIEW,rewrite), issue=issue.issue, review=rewrite)
    with pytest.raises(ValueError, match="Resume"):
        p.advance_drill(plan, "exit", late_revision, resume=first)
    corrupted = {"id": first["id"], "body": {**first["body"], "ending_cash_paise": 0}}
    with pytest.raises(ValueError, match="Resume"):
        p.advance_drill(plan, "entry", review, resume=corrupted)
    other = make_drill(issue, "exit_bid_lost")
    with pytest.raises(ValueError, match="Resume"):
        p.advance_drill(other, "exit", review, resume=first)
    with pytest.raises(ValueError, match="Drill plan"):
        p.advance_drill(plan.model_copy(update={"id": "f"*64}), "issue")


@pytest.mark.parametrize("terminator", (b"\n", b"\r\n"))
def test_cli_new_process_can_resume_and_export_byte_identical_result(exports, tmp_path, terminator):
    import json
    import subprocess
    import sys
    from pathlib import Path
    from evidence.storage import canonical

    issue, review = exports
    plan = make_drill(issue, "exit_bid_recovers")
    issue_file, review_file, risk_file, plan_file, receipt = (
        tmp_path / name for name in ("issue.json", "review.json", "reg.json", "plan.json", "receipt.json")
    )
    for path, model in ((issue_file, issue), (review_file, review), (risk_file, plan.body.registration)):
        path.write_bytes(canonical(model.model_dump(mode="json")).encode())
    engine = Path(p.__file__).resolve().parents[1]

    def cli(*args):
        command = [sys.executable, "-B", "-m", "monument.paper_rehearsal", *(str(a) for a in args)]
        return subprocess.check_output(command, cwd=engine)

    plan_file.write_bytes(cli("plan-drill", risk_file, issue_file, "--scenario", "exit_bid_recovers")
                          .rstrip(b"\r\n") + terminator)
    assert json.loads(plan_file.read_bytes())["id"] == plan.id
    receipt.write_bytes(cli("advance-drill", plan_file, "--stage", "entry", "--review", review_file)
                        .rstrip(b"\r\n") + terminator)
    with_resume = cli("advance-drill", plan_file, "--stage", "exit", "--review", review_file, "--resume", receipt)
    assert cli("advance-drill", plan_file, "--stage", "exit", "--review", review_file) == with_resume
    body = json.loads(with_resume)["body"]
    assert body["status"] == "closed" and body["execution"] == "disabled"
    assert len(body["events"]) == 2
