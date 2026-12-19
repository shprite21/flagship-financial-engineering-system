"""Boundary checks for simulated print selection, state conflicts and source drift."""
from datetime import timedelta

import pytest

from data import activity_path
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store
from monument import momentum as m, price_momentum as price, replay_flow, snapshots, tape


@pytest.fixture
def scenario(tmp_path):
    db=Store(tmp_path)
    anchor=snapshots.publish(db,SyntheticChain(),"monthly","recovered")
    frame=tape.create(db,tape.Request(anchor=anchor.id,contract="NIFTY-20261230-25050-PE",latency="delayed"))
    saved=tape.verified(tape.export(db,frame.id))
    return db,saved,m.calculate(m.Request(tape=frame.id,minute=18,scenario="late"),saved)


def test_activation_requires_both_prices_and_activity():
    def value(score,reason=None):
        return price.Move(minutes=5,score=score,reason=reason)
    for a,b,volume,expected in (
        (value(None,"zero_variance"),value(.3),2,"price_unavailable"),
        (value(-.3),value(-.3),None,"activity_unavailable"),
        (value(.7),value(-.2),3,"mixed"),(value(.7),value(0),1,"mixed"),
        (value(-.3),value(-.2),1,"negative"),(value(-.3),value(-.2),.999,"thin"),
    ):
        assert m.confirm(a,b,volume)==expected


def test_bad_print_clocks_and_price_references(scenario):
    _,saved,e=scenario
    start=e.activity.start
    sample=saved.body.samples[:4]
    names=tuple(s.contract for s in e.activity.series)
    expiry=tuple(s.expiry for s in e.activity.series)
    early=sample[0].future.model_copy(update={"received":start-timedelta(seconds=1)})
    malformed=(sample[0].model_copy(update={"future":early}),*sample[1:])
    for seq,keys,dates in ((sample[:-1],names,expiry),(sample,(names[0],)*3,expiry),
                           (sample,names,(start,)*3),(sample[::-1],names,expiry),(malformed,names,expiry)):
        with pytest.raises(ValueError):
            activity_path.generate(start,seq,keys,dates,"normal")
    ref=e.activity.spot
    with pytest.raises(ValueError):
        price.pivots(ref.model_copy(update={"low":ref.high+1}))
    with pytest.raises(ValueError):
        price.strength([],ref)
    bad=e.bars[0].spot.model_copy(update={"twap":None})
    with pytest.raises(ValueError):
        price.strength([bad],ref)
    late=bad.model_copy(update={"received":e.bars[-1].end})
    bars=(e.bars[0].model_copy(update={"spot":late}),*e.bars[1:])
    with pytest.raises(ValueError,match="receipt"):
        list(m.observe(bars,e.study.model,e.activity))
    side=list(replay_flow.states(e.activity.series[2],e.bars))
    assert len(side)==18 and side[-2].oi is None and side[-1].oi_change is None
    assert e.study.history[16].premiums[1].reason=="price_gap"
    assert e.study.history[16].premiums[0].reason is None


def test_rebuild_rejects_inconsistent_stored_counter_and_revision(scenario,monkeypatch):
    db,saved,e=scenario
    req=e.study.request
    bad=e.model_dump(mode="json")
    bad["activity"]["series"][0]["initial_oi"]+=1
    key=db.put(m.KIND,bad)
    with pytest.raises(ValueError,match="Mismatched activity"):
        m.read(db,key)
    with pytest.raises(ValueError,match="tape or source"):
        m.calculate(req.model_copy(update={"tape":"0"*64}),saved)
    truncated=saved.body.series.model_copy(update={"minutes":e.bars[:-1]})
    body=saved.body.model_copy(update={"series":truncated})
    with pytest.raises(ValueError,match="Incomplete tape"):
        m.calculate(req,saved.model_copy(update={"body":body}))
    monkeypatch.setattr(snapshots,"identity",lambda:None)
    with pytest.raises(ValueError,match="snapshot implementation"):
        m.create(db,req)
