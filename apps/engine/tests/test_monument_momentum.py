"""Independent checks of the clock, scale and counter boundaries on the synthetic replay."""
import json
import subprocess
import sys
from math import exp

from fastapi.testclient import TestClient
import numpy as np
import pytest

import flagship_api
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical, digest
from monument import attribution, forecasts, momentum as m, snapshots, tape
from monument import price_momentum as price, replay_flow as flow


@pytest.fixture()
def fixture(tmp_path):
    db = Store(tmp_path)
    anchor = snapshots.publish(db, SyntheticChain(), "weekly", "fresh")
    frame = tape.create(db,tape.Request(anchor=anchor.id,contract="NIFTY-20261218-25000-CE",latency="delayed"))
    raw = tape.export(db,frame.id)
    saved = tape.verified(raw)
    def run(n=60, scenario="normal"):
        return m.calculate(m.Request(tape=frame.id,minute=n,scenario=scenario),saved)
    return db,raw,saved,run


def test_history_is_causal_and_uses_only_prior_scale(fixture):
    _,_,saved,run = fixture
    e = run()
    history = e.study.history
    for n in (1,16,17,18,26,30,51):
        prefix = run(n)
        assert prefix.study.history==history[:n]
        assert all(len(s.points)==4*n and all(len(d.lots)==n for d in s.prior) for s in prefix.activity.series)
        assert prefix.study.as_of==e.bars[n-1].end
    for i,h in enumerate((1,5,15,30)):
        assert history[h+19].spot.moves[i].reason=="warmup"
        assert history[h+20].spot.moves[i].reason is None
        for stream in ("spot","future"):
            y=np.log([getattr(row,stream).last for row in e.bars])
            change=y[-1]-y[-h-1]
            score=getattr(history[-1],stream).moves[i]
            scale=np.sqrt(h*np.mean(np.diff(y[-h-21:-h])**2))
            assert score.scale==pytest.approx(scale)
            assert score.score==pytest.approx(np.tanh(change/scale))
            assert score.simple==pytest.approx(exp(change)-1)
            assert score.slope==pytest.approx(np.polyfit(range(h+1),y[-h-1:],1)[0])
            assert score.r2==pytest.approx(np.corrcoef(range(h+1),y[-h-1:])[0,1]**2)
    assert history[-1].spot.moves[1].score==attribution.observe(forecasts.observe(e.bars,False)).momentum
    other=saved.model_copy(deep=True)
    object.__setattr__(other.body.samples[120].CE,"value",.01)
    object.__setattr__(other.body.series.minutes[30].spot,"last",.01)
    frozen=run(30)
    assert m.calculate(frozen.study.request,other)==frozen


def test_trend_ranges_and_edges(fixture):
    e=fixture[-1]()
    rows=[b.spot for b in e.bars]
    ref=e.activity.spot
    result=price.strength(rows,ref)
    tr=[max(c.high,prev)-min(c.low,prev) for c,prev in zip(rows,[ref.close]+[c.last for c in rows[:-1]])]
    assert result.atr14==pytest.approx(np.mean(tr[-14:]))
    assert result.opening_high==max(c.high for c in rows[:15])
    assert result.day_low==min(c.low for c in rows)
    assert price.rsi([]) is None and price.rsi([0.]*14)==50
    assert price.rsi([1.]*17)==100 and price.rsi([-1.]*18)==0
    assert price.rsi([1.]*14+[-13.])==50
    flat=[rows[0].model_copy(update=dict(first=100.,last=100.,high=100.,low=100.,twap=100.))]*26
    s=price.strength(flat,ref)
    assert s.moves[1].reason=="zero_variance" and s.moves[1].r2 is None
    assert s.lag1 is s.skew is s.persistence is s.width_ratio is None
    assert s.breakout=="inside" and s.parkinson==0
    spike=flat[-1].model_copy(update=dict(high=120.,last=120.))
    assert price.strength(flat[:-1]+[spike],ref).moves[1].reason=="outside_domain"
    assert price.strength(flat[:-1]+[spike],ref).breakout=="above"
    assert e.study.spot_levels.pivot==pytest.approx((ref.high+ref.low+ref.close)/3)


def test_counter_shocks_do_not_change_prices(fixture):
    run=fixture[-1]
    base=run()
    for scenario,missing,fail_through in (("late",[17,18],22),("reset",[17],21)):
        trial=run(60,scenario)
        assert base.bars==trial.bars and base.study.history[:16]==trial.study.history[:16]
        states=trial.study.history
        assert [r.minute for r in states if r.activity[0].one.lots is None]==missing
        assert [r.minute for r in states[4:] if r.activity[0].five.relative is None]==list(range(17,fail_through+1))
        assert all(r.activity[0].vwap is None for r in states[16:])
        assert all(a.activity[1:]==b.activity[1:] for a,b in zip(base.study.history,states))
        assert states[-1].activity[0].five==base.study.history[-1].activity[0].five
    surge=run(30,"surge").study.history
    normal=base.study.history
    assert surge[:-1]==normal[:29] and surge[-1].spot==normal[29].spot
    for j in (0,1):
        a,b=surge[-1].activity[j],normal[29].activity[j]
        assert a.one.lots==8*b.one.lots and a.five.lots==b.five.lots+7*b.one.lots
    assert surge[-1].activity[2]==normal[29].activity[2]
    assert normal[16].premiums[0].reason=="price_gap" and normal[17].premiums[0].reason=="prior_gap"
    assert normal[18].premiums[0].acceleration is None
    for p in normal[29].premiums:
        assert p.residual==pytest.approx(p.change-p.prior_delta*(base.bars[29].spot.last-base.bars[28].spot.last))
        assert p.change==pytest.approx(p.equivalent*p.prior_delta)
    remote=base.study.model.model_copy(update=dict(strike=100000.))
    assert list(flow.premiums("CE",base.bars[:2],remote))[1].reason=="small_delta"


def test_counter_history_and_clock(fixture):
    e=fixture[-1](5)
    s=e.activity.series[0]
    inc=list(flow.increments(s,e.activity.start,5))
    assert flow.volume(inc,s.prior[1:],5,1).reason=="short_history"
    for count,err in ((0,"zero_expected"),(3,"no_variation")):
        prior=[p.model_copy(update=dict(lots=(count,)*5)) for p in s.prior]
        v=flow.volume(inc,prior,5,5)
        assert v.reason==err and v.z is None
        assert (v.relative is None)==(count==0)
    for obj,field,bad in ((s,"contract","wrong"),(s.prior[0],"available",e.study.as_of),
                          (s.points[3],"received",e.study.as_of),(s.points[3],"price",1.),
                          (s.points[3],"event",s.points[2].event),(e.activity.spot,"as_of",e.activity.start),
                          (s,"expiry",e.study.as_of),(e.bars[2],"start",e.bars[1].start)):
        old=getattr(obj,field)
        object.__setattr__(obj,field,bad)
        with pytest.raises(ValueError):
            list(m.observe(e.bars,e.study.model,e.activity))
        object.__setattr__(obj,field,old)


def test_replay_and_resealed_changes(fixture,tmp_path):
    db,raw,saved,run=fixture
    study=run(30,"reset").study
    key=m.create(db,study.request).id
    data=m.export(db,key)
    assert m.replay(data,raw)==study
    files=tmp_path/"activity.json",tmp_path/"tape.json"
    for file,blob in zip(files,(data,raw)):
        file.write_bytes(blob)
    result=json.loads(subprocess.check_output([sys.executable,"-B","-m","monument.momentum",*files]))
    assert result["verified"] and result["tape"]==saved.id and result["signal"]=="NO SIGNAL"
    for field in ("price","volume","input","contract","score","clock","source"):
        envelope=json.loads(data)
        b=envelope["body"]
        last=b["study"]["history"][-1]
        if field=="price":b["bars"][0]["spot"]["last"]+=1
        if field=="volume":b["activity"]["series"][0]["points"][4]["counter"]+=1
        if field=="contract":b["activity"]["series"][1]["contract"]="substitute"
        if field=="score":last["spot"]["moves"][1]["score"]+=.001
        if field=="clock":last["received"]=last["end"]
        if field=="source":b["study"]["source"]="0"*64
        if field=="input":last["inputs"]="0"*64
        envelope["id"]=digest(dict(kind=m.KIND,body=b))
        with pytest.raises(ValueError):
            m.replay(canonical(envelope).encode(),raw)
    for a,b in ((b"[]",raw),(data+b" ",raw),(data,data),(data,raw+b" "),(b"0"*2_000_001,raw)):
        with pytest.raises(ValueError):
            m.replay(a,b)


def test_only_scoped_authenticated_access(fixture,monkeypatch):
    db,raw,saved,_=fixture
    monkeypatch.setattr(flagship_api,"_store",db)
    monkeypatch.setenv("Q_ENGINE_TOKEN","test-private-momentum")
    client=TestClient(flagship_api.app)
    route="/api/research/monument/momentum"
    selection=dict(tape=saved.id,minute=30,scenario="late")
    assert client.post(route,json=selection).status_code==403
    client.headers["x-q-engine-token"]="test-private-momentum"
    for change in (dict(minute=0),dict(minute=61),dict(minute=True),dict(scenario="live"),dict(orders=True)):
        assert client.post(route,json=selection|change).status_code==422
    assert client.post(route,json=selection|dict(tape="a"*64)).status_code==404
    view=client.post(route,json=selection).json()
    item=route+"/"+view["id"]
    assert client.get(item).json()==view
    export=client.get(item+"/export")
    assert b"test-private-momentum" not in export.content and m.replay(export.content,raw).execution=="disabled"
    monkeypatch.setattr(db,"put",lambda *_: (_ for _ in ()).throw(OSError("secret-path")))
    failed=client.post(route,json=selection)
    assert failed.status_code==503 and "secret-path" not in failed.text
