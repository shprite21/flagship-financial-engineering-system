"""Independent economics and causal checks for the bounded rank replay."""
from datetime import timedelta
from decimal import Decimal
import json
import subprocess
import sys

import pytest

from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical
from monument import candidate_rank as rank, decisions, snapshots, tape


@pytest.fixture(scope="module")
def inputs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("rank-input")
    store = Store(folder)
    weekly = snapshots.publish(store,SyntheticChain(),"weekly","fresh")
    monthly = snapshots.publish(store,SyntheticChain(),"monthly","fresh")
    anchor = snapshots.package(store,monthly.id)
    chosen = next(x.instrument for x in weekly.chain.legs if x.instrument.strike==25000 and x.instrument.side=="CE")
    frame = tape.create(store,tape.Request(anchor=weekly.id,contract=chosen.contract,latency="regular"))
    evidence = decisions.path(store,frame.id)
    source = folder/"tape.json"
    source.write_bytes(tape.export(store,frame.id))
    companion = folder/"companion.json"
    companion.write_bytes(canonical(anchor.model_dump(mode="json")).encode())
    return folder,source,companion,evidence,anchor


def test_common_clock_nearest_listed_strikes_and_model_cost(inputs):
    *_, ev, other = inputs
    frozen = rank.freeze(ev,other,30)
    book = frozen.book
    assert book.signal=="NO SIGNAL" and book.execution=="disabled" and len(book.candidates)==12
    assert book.anchors==(ev.anchor.id,other.id)
    assert book.horizon-book.cutoff==timedelta(minutes=15)
    assert len({c.contract for c in book.candidates})==12
    assert book.strike_reference=="last_closed_spot"
    for expiry in {c.expiry for c in book.candidates}:
        listed = ev.anchor if expiry==ev.anchor.body.inputs.expiry else other
        expected = set(sorted({c.strike for c in listed.body.inputs.contracts},
                              key=lambda strike:(abs(strike-book.strike_reference_spot),strike))[:3])
        assert {c.strike for c in book.candidates if c.expiry==expiry}==expected
    for group, rows in zip(book.pairs,zip(book.candidates[::2],book.candidates[1::2]),strict=True):
        issue=group.issue
        assert issue.cutoff==book.cutoff and issue.horizon==book.horizon
        assert issue.closes==book.pairs[0].issue.closes and issue.prediction==book.pairs[0].issue.prediction
        for row, contract, value in zip(rows,issue.terms.legs,issue.legs,strict=True):
            q, ins = value.quote, contract.instrument
            assert row.contract==ins.contract and q.received<=book.cutoff and q.symbol==ins.symbol
            capital = Decimal(str(q.ask))*ins.lot*ins.multiplier+40+Decimal(str(ins.tick))*2*ins.lot*ins.multiplier
            assert row.entry_proxy_inr==float(capital)
            expected = Decimal(str(value.mean_inr))/capital
            assert row.mean_fraction_of_cost==float(round(expected,8))
            if row.illustrative_rank is not None:
                assert row.mean_stressed_inr>0 and not row.reasons
    eligible = [c for c in book.candidates if not c.reasons]
    if eligible:
        ordered = sorted(eligible,key=lambda c:(-c.mean_fraction_of_cost,-c.worst_fraction_of_cost,
                                                c.expiry,c.strike,c.contract))
        assert book.selected_contract==ordered[0].contract
        assert [c.illustrative_rank for c in ordered]==list(range(1,len(ordered)+1))
    else:
        assert book.selected_contract is None


def test_aim_is_stressed_relative_value_then_stable_tie(inputs):
    *_,ev,other=inputs
    rows=list(rank.freeze(ev,other,30).book.candidates[:3])
    rows=[c.model_copy(update={"reasons":(),"mean_fraction_of_cost":a,"worst_fraction_of_cost":b})
          for c,a,b in zip(rows,(.01,.04,.04),(-.03,-.04,-.02),strict=True)]
    ranked, chosen=rank.ranks(tuple(rows))
    assert chosen==rows[2].contract
    assert [c.illustrative_rank for c in ranked]==[3,2,1]
    a=rows[1].model_copy(update={"worst_fraction_of_cost":rows[2].worst_fraction_of_cost})
    expected=min((a,rows[2]),key=lambda c:(c.expiry,c.strike,c.contract)).contract
    assert rank.ranks((rows[2],a))[1]==rank.ranks((a,rows[2]))[1]==expected


def test_future_perturbation_cannot_change_frozen_rank(inputs):
    *_,ev,other=inputs
    a=rank.freeze(ev,other,30)
    i=next(j for j,sample in enumerate(ev.samples) if sample.event >= a.book.cutoff+decisions.LATENCY)
    changed=ev.samples[i].model_copy(update={"spot":ev.samples[i].spot.model_copy(update={"value":25199.5})})
    after=ev.model_copy(update={"samples":(*ev.samples[:i],changed,*ev.samples[i+1:])})
    assert rank.freeze(after,other,30)==a
    assert rank.reveal(a,after,other)!=rank.reveal(a,ev,other)
    i=119
    current=ev.samples[i].model_copy(update={"CE":ev.samples[i].CE.model_copy(
        update={"received":a.book.cutoff+timedelta(microseconds=1)})})
    now=ev.model_copy(update={"samples":(*ev.samples[:i],current,*ev.samples[i+1:])})
    affected=rank.freeze(now,other,30)
    for untouched, row in zip(a.book.candidates,affected.book.candidates,strict=True):
        assert row.contract==untouched.contract
        if row.side=="CE":
            assert "missing_quote" in row.reasons and row.illustrative_rank is None
        else:
            assert row.mean_fraction_of_cost==untouched.mean_fraction_of_cost
    with pytest.raises(ValueError,match="prefix"):
        rank.reveal(a,now,other)


def test_warmup_mismatched_anchor_missing_book_and_bad_clock(inputs):
    folder,*_,ev,other=inputs
    early=rank.freeze(ev,other,2)
    assert early.book.selected_contract is None
    assert all(c.reasons and c.illustrative_rank is None for c in early.book.candidates)
    with pytest.raises(ValueError,match="synchronized"):
        rank.freeze(ev,ev.anchor,30)
    store=Store(folder)
    later=snapshots.publish(store,SyntheticChain(),"monthly","recovered")
    with pytest.raises(ValueError,match="synchronized"):
        rank.freeze(ev,snapshots.package(store,later.id),30)
    for invalid in (True,45,0,30.0):
        with pytest.raises(ValueError,match="clock"):
            rank.freeze(ev,other,invalid)
    leg=ev.anchor.body.result.legs[0]
    assert rank.terms((leg.model_copy(update={"quote":None}),),ev.anchor.body.result)[0] is None


def test_cli_issue_reveal_verify_and_no_mutation(inputs):
    folder,source,companion,*_=inputs
    issue, outcome=folder/"rank.json",folder/"rank-reviewed.json"
    cmd=[sys.executable,"-B","-m","monument.candidate_rank"]
    arg=["--tape",str(source),"--companion",str(companion)]
    frozen=json.loads(subprocess.check_output(cmd+["freeze",*arg,"--minute","30","--output",str(issue)]))
    first=issue.read_bytes()
    result=json.loads(subprocess.check_output(cmd+["reveal",*arg,"--package",str(issue),"--output",str(outcome)]))
    assert frozen["candidates"]==12 and frozen["id"]!=result["id"] and not frozen["review"] and result["review"]
    assert frozen["signal"]==result["signal"]=="NO SIGNAL"
    assert issue.read_bytes()==first
    assert json.loads(subprocess.check_output(cmd+["verify",*arg,"--package",str(outcome)]))==result
    out=json.loads(outcome.read_bytes())
    assert out["review"]["issue_id"]==frozen["id"] and len(out["review"]["pairs"])==6
    for p in out["review"]["pairs"]:
        assert all(leg["status"]=="matured" for leg in p["outcomes"])
    bad=folder/"rank-mutated.json"
    mutated=rank.load_package(issue)
    rows=list(mutated.book.candidates)
    rows[0]=rows[0].model_copy(update={"mean_stressed_inr":999.})
    edited=mutated.book.model_copy(update={"candidates":tuple(rows)})
    forged=mutated.model_copy(update={"id":decisions.key(rank.ISSUE_KIND,edited),"book":edited})
    bad.write_bytes(canonical(forged.model_dump(mode="json")).encode())
    completed=subprocess.run(cmd+["verify",*arg,"--package",str(bad)],text=True,capture_output=True)
    assert completed.returncode!=0 and "does not replay" in completed.stderr
