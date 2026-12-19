"""Independent clock, replication and disclosure checks against persisted simulated paths."""
from datetime import timedelta
import json
import math
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

import flagship_api
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical
from monument import snapshots, tape
from monument.intraday import Request, bars, sample_path, terms


def fixture(root, cycle="weekly", scenario="fresh", side="CE", latency="delayed"):
    store = Store(root)
    item = snapshots.publish(store,SyntheticChain(),cycle,scenario)
    selected = next(leg.instrument for leg in item.chain.legs
                    if leg.instrument.strike == 25000 and leg.instrument.side == side)
    return store, item, Request(anchor=item.id,contract=selected.contract,latency=latency)


@pytest.mark.parametrize("cycle,side", [("weekly","CE"),("monthly","PE")])
def test_hour_prices_ohlc_and_independent_parity(tmp_path,cycle,side):
    store, anchor, spec = fixture(tmp_path,cycle=cycle,side=side,latency="regular")
    saved = tape.create(store,spec)
    evidence = tape.replay(tape.export(store,saved.id)).body
    model = saved.model
    assert saved.cutoff == model.start + timedelta(minutes=30)
    assert saved.model.start > anchor.chain.cutoff
    assert len(evidence.samples) == 240
    for i, tick in enumerate(evidence.samples):
        assert tick.event == model.start + timedelta(seconds=i*15)
        remaining = (model.expiry-tick.event).total_seconds()/31536000
        fair = tick.spot.value*math.exp(-model.dividend*remaining) - model.strike*math.exp(-model.rate*remaining)
        assert tick.CE.value - tick.PE.value == pytest.approx(fair,abs=2e-10)
        fraction = (model.future_expiry-tick.event)/(model.future_expiry-model.start)
        assert tick.future.value - tick.spot.value == pytest.approx(anchor.chain.basis*fraction,abs=1e-9)
    for width, rows in [(1,evidence.series.minutes),(5,evidence.series.five)]:
        assert len(rows)==60//width
        for name in ["spot","future","CE","PE"]:
            path = [getattr(tick,name).value for tick in evidence.samples]
            ema = None
            for j,row in enumerate(rows):
                c = getattr(row,name)
                values = path[j*4*width:(j+1)*4*width]
                assert [c.first,c.high,c.low,c.last]==[values[0],max(values),min(values),values[-1]]
                assert c.twap == pytest.approx(sum(path[:(j+1)*4*width])/((j+1)*4*width),abs=1e-9)
                assert c.last_event <= c.received <= row.end
                if j==19:
                    ema = sum(getattr(r,name).last for r in rows[:20])/20
                elif j>=20:
                    ema = (19*ema+2*c.last)/21
                if ema is None:
                    assert c.ema20 is None
                else:
                    assert c.ema20 == pytest.approx(ema,abs=1e-9)


def test_minute_deadlines_and_missing_marks_survive_aggregation(tmp_path):
    store, item, spec = fixture(tmp_path)
    frame = tape.create(store,spec)
    end = tape.project(store,frame.id,60)
    assert end.minutes[16].CE is None and end.five[3].CE is None
    assert all(row.PE and row.spot and row.future for row in end.minutes)
    assert all(row.CE is not None for j,row in enumerate(end.minutes) if j != 16)
    assert end.minutes[35].CE.ema20 is None and end.minutes[36].CE.ema20 > 0
    assert end.minutes[-1].CE.twap is None and end.minutes[-1].spot.twap > 0
    model = terms(item.chain,spec)
    path = list(sample_path(model))
    before = path[67]
    deadline = path[68].event
    assert before.CE.received == deadline+timedelta(seconds=5)
    for micros, complete in ((-1,True),(0,True),(1,False)):
        ce=before.CE.model_copy(update={"received":deadline+timedelta(microseconds=micros)})
        path[67]=before.model_copy(update={"CE":ce})
        for width in (1,5):
            assert (bars(model.start,tuple(path),width)[16//width].CE is not None)==complete
    path[67]=before.model_copy(update={"event":path[68].event})
    with pytest.raises(ValueError,match="irregular"):
        bars(model.start,tuple(path),1)
    path[67]=before.model_copy(update={"spot":before.spot.model_copy(update={"received":before.event-timedelta(microseconds=1)})})
    with pytest.raises(ValueError,match="irregular"):
        bars(model.start,tuple(path),5)


@pytest.mark.parametrize("scenario",["stale","partial","crossed"])
def test_no_synthetic_replacement_for_bad_inputs(tmp_path,scenario):
    store, item, spec = fixture(tmp_path,scenario=scenario,side="PE")
    with pytest.raises(ValueError,match="complete"):
        tape.create(store,spec)
    with store.db() as db:
        assert db.execute("SELECT count(*) FROM artifacts WHERE kind=?",(tape.KIND,)).fetchone()[0]==0


def test_counterfactual_switch_keeps_path_and_cannot_rewrite_inputs(tmp_path):
    store, item, spec = fixture(tmp_path)
    other = spec.model_copy(update={"latency":"regular"})
    a = tape.create(store,spec)
    b = tape.create(store,other)
    assert a.id!=b.id and a.minutes[:16]==b.minutes[:16]
    assert [row.spot for row in a.minutes]==[row.spot for row in b.minutes]
    assert [row.PE for row in a.minutes]==[row.PE for row in b.minutes]
    assert tape.create(store,spec)==a
    for wrong in [spec.model_copy(update={"contract":"OTHER"}),spec.model_copy(update={"anchor":"1"*64})]:
        with pytest.raises(ValueError):
            tape.create(store,wrong)
    for n in (0,61,-1,True,4.6):
        with pytest.raises(ValueError):
            tape.project(store,a.id,n)
    assert tape.project(store,a.id,4).five==()
    for n in (1,5,16,17,19,20,30,59,60):
        frame=tape.project(store,a.id,n)
        assert len(frame.minutes)==n and len(frame.five)==n//5
        assert frame.minutes[-1].end==frame.cutoff
        assert all(bar.end<=frame.cutoff for bar in (*frame.minutes,*frame.five))
    changed=store.get(a.id,tape.KIND)
    changed["series"]["minutes"][0]["spot"]["last"]+=1
    bad=store.put(tape.KIND,changed)
    with pytest.raises(ValueError,match="Recomputed"):
        tape.project(store,bad,1)
    assert snapshots.read(store,item.id)==item


def test_reopen_offline_and_authorized_interface(tmp_path,monkeypatch):
    store,item,spec=fixture(tmp_path)
    monkeypatch.setattr(flagship_api,"_store",store)
    monkeypatch.setenv("Q_ENGINE_TOKEN","private-fixture")
    api=TestClient(flagship_api.app)
    url="/api/research/monument/tapes"
    body=spec.model_dump()
    assert api.post(url,json=body).status_code==403
    api.headers["x-q-engine-token"]="private-fixture"
    for extra in (dict(order=True),dict(latency="invalid"),dict(provider="live"),dict(seed="1")):
        assert api.post(url,json={**body,**extra}).status_code==422
    assert api.post(url,json={**body,"contract":"UNKNOWN"}).status_code==409
    response=api.post(url,json=body).json()
    assert response["minute"]==30 and len(response["minutes"])==30
    assert "samples" not in response and response["execution"]=="disabled"
    key=response["id"]
    assert api.get(url+"/"+key+"/frames/61").status_code==422
    prefix=api.get(url+"/"+key+"/frames/1").json()
    assert len(prefix["minutes"])==1 and prefix["five"]==[]
    assert api.get(url+"/"+"1"*64+"/frames/1").status_code==404
    saved=api.get(url+"/"+key+"/export")
    assert saved.content == tape.export(Store(tmp_path),key)
    assert b"private-fixture" not in saved.content
    exported=tmp_path/"session.json"
    exported.write_bytes(saved.content)
    command=[sys.executable,"-B","-m","monument.tape",str(exported)]
    verified=json.loads(subprocess.check_output(command,timeout=30))
    assert verified["verified"] and verified["samples"]==240 and verified["id"]==key
    raw=json.loads(saved.content)
    raw["body"]["samples"][0]["CE"]["value"]=0.1
    exported.write_text(canonical(raw),encoding="utf8")
    assert subprocess.run(command,capture_output=True,timeout=30).returncode==2
