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
