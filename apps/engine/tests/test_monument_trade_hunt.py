"""Causal clock, counter and quote oracles for synthetic Trade Hunt."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import subprocess
import sys

import pytest

from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical
from monument import candidate_rank as ranking, decisions, snapshots, tape, trade_hunt as h


@pytest.fixture(scope="module")
def fixture(tmp_path_factory):
    where = tmp_path_factory.mktemp("trade-hunt")
    store = Store(where)
    base = snapshots.publish(store,SyntheticChain(),"weekly","fresh")
    twin = snapshots.publish(store,SyntheticChain(),"monthly","fresh")
    instrument = next(l.instrument for l in base.chain.legs if l.instrument.strike==25000 and l.instrument.side=="CE")
    path = tape.create(store,tape.Request(anchor=base.id,contract=instrument.contract,latency="regular"))
    evidence, companion = decisions.path(store,path.id),snapshots.package(store,twin.id)
    frozen = ranking.freeze(evidence,companion,30)
    files = {k:where/(k+".json") for k in ("tape","companion","rank")}
    files["tape"].write_bytes(tape.export(store,path.id))
    files["companion"].write_bytes(canonical(companion.model_dump(mode="json")).encode())
    files["rank"].write_bytes(canonical(frozen.model_dump(mode="json")).encode())
    return where,evidence,companion,frozen,files


def test_hand_counter_oracle_keeps_current_out_of_prior_mean():
    start = datetime(2026,12,14,5,tzinfo=timezone.utc)
    cut = start+5*h.STEP
    session,version = "2026-12-14","a"*64
    def counter(i,n,late=0):
        t=start+i*h.STEP
        return h.Counter(contract="SIM-CE",version=version,session=session,sequence=i,event=t,
                         received=t+timedelta(seconds=late),cumulative=n)
    rows=tuple(counter(i,n) for i,n in enumerate((0,10,22,30,90)))
    read=lambda x:h.activity_for(x,"SIM-CE",version,session,start,cut,3)
    result=read(rows)
    assert [w.increment for w in result.prior]==[10,12,8]
    assert result.expected_units==10 and result.current.increment==60 and result.rvol==6
    assert result.current.start==cut-2*h.STEP and result.current.deadline==cut
    assert read((*rows,counter(5,999,1)))==result
    assert read((*rows[:-1],counter(4,90,10)))==result.model_copy(update={
        "current":result.current.model_copy(update={"closing":counter(4,90,10)})})
    assert read((*rows[:-1],counter(4,90,11))).reasons==("missing_or_late_endpoint",)
    assert read((*rows[:-1],counter(4,9))).reasons==("counter_reset",)
    with pytest.raises(ValueError,match="Duplicate"):
        read((rows[0],*rows))


def test_quote_side_thresholds_premium_clock_and_no_trade_boundary(fixture):
    _,ev,comp,frozen,_ = fixture
    request=h.Settings(ce=h.SideRule(min_increment=700),pe=h.SideRule(min_increment=701))
    audit=h.evaluate(ev,comp,frozen,request)
    assert audit.body.no_trade and audit.body.signal=="NO SIGNAL" and audit.body.execution=="disabled"
    assert len(audit.body.candidates)==12
    for row in audit.body.candidates:
        a,p=row.activity,row.premium
        assert a.current.increment==700 and a.rvol==pytest.approx(700/a.expected_units)
        assert a.current.closing.sequence==h.PULSE
        assert all(w.end<=a.current.start for w in a.prior)
        assert a.current.end-a.current.start==h.STEP
        assert a.current.closing.contract==p.current_quote.symbol.removeprefix("SIM:")
        assert p.current_quote.event-p.prior_quote.event==timedelta(seconds=15)
        assert max(p.current_quote.received,p.prior_quote.received)<=frozen.book.cutoff
        mid=lambda q:sum(Decimal(str(v)) for v in (q.bid,q.ask))/2
        expected=float(mid(p.current_quote)-mid(p.prior_quote))
        assert p.movement_points==expected
        assert p.delta_adjusted_movement_points==pytest.approx(
            expected-p.prior_model_delta*(ev.samples[119].spot.value-ev.samples[118].spot.value))
        assert row.checks[0].state==("PASS" if row.side=="CE" else "FAIL")
        assert row.state==("ACTIVITY_ONLY" if row.side=="CE" else "BELOW_THRESHOLDS")


@pytest.mark.parametrize("pattern,reason",[
    ("missing","missing_or_late_endpoint"),
    ("late","missing_or_late_endpoint"),
    ("reset","counter_reset"),
    ("zero_history","zero_expected_volume"),
])
def test_nontradable_activity_and_no_late_repair(fixture,pattern,reason):
    _,ev,comp,frozen,_ = fixture
    result=h.evaluate(ev,comp,frozen,h.Settings(pattern=pattern))
    assert all(reason in row.activity.reasons and row.activity.rvol is None and
               row.state=="INSUFFICIENT_EVIDENCE" for row in result.body.candidates)
    if pattern=="late":
        later=ranking.freeze(ev,comp,31)
        next_=h.evaluate(ev,comp,later,h.Settings(pattern=pattern))
        for row in next_.body.candidates:
            recorded=next(w for w in row.activity.prior if w.end==frozen.book.cutoff-h.STEP)
            assert recorded.closing is None and recorded.reason=="missing_or_late_endpoint"
            assert "baseline_gap_or_reset" in row.activity.reasons


def test_later_observations_cannot_change_issue_scan(fixture):
    _,ev,comp,frozen,_ = fixture
    sample=ev.samples[130]
    changed=sample.model_copy(update={"spot":sample.spot.model_copy(update={"value":27000.})})
    altered=ev.model_copy(update={"samples":(*ev.samples[:130],changed,*ev.samples[131:])})
    assert h.evaluate(altered,comp,frozen,h.Settings())==h.evaluate(ev,comp,frozen,h.Settings())


def test_real_cli_scan_and_verify_reject_changed_bytes(fixture):
    where,ev,comp,frozen,files = fixture
    cmd=[sys.executable,"-B","-m","monument.trade_hunt"]
    src=[x for k,p in files.items() for x in ("--"+k,str(p))]
    dest=where/"report.json"
    build=json.loads(subprocess.check_output([*cmd,"scan",*src,"--output",str(dest)]))
    verify=json.loads(subprocess.check_output([*cmd,"verify",*src,"--report",str(dest)]))
    assert verify==build and verify["signal"]=="NO SIGNAL" and verify["candidates"]==12
    stored=h.Export.model_validate_json(dest.read_bytes())
    forged=stored.body.model_copy(update={"execution":"enabled"})
    bad=where/"bad.json"
    bad.write_bytes(canonical(h.Export(id=decisions.key(h.KIND,forged),body=forged).model_dump(mode="json")).encode())
    failure=subprocess.run([*cmd,"verify",*src,"--report",str(bad)],capture_output=True)
    assert failure.returncode==2
    rev=where/"review.json"
    rev.write_bytes(canonical(ranking.reveal(frozen,ev,comp).model_dump(mode="json")).encode())
    refusal=subprocess.run([*cmd,"verify","--rank",str(rev),
                            "--tape",str(files["tape"]),"--companion",str(files["companion"]),
                            "--report",str(dest)],capture_output=True)
    assert refusal.returncode==2 and b"not an outcome review" in refusal.stderr
