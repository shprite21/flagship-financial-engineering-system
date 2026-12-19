"""Hand arithmetic, clock, replay and failure checks for the paired constituent experiment."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import subprocess
import sys

from fastapi.testclient import TestClient
import numpy as np
import pytest

import flagship_api
from data.index_members import Universe
from data.synthetic_breadth import generate
from data.synthetic_chain import START, SyntheticChain
from evidence.storage import Store, canonical, digest
from monument import breadth, participation as api, snapshots


def inputs():
    return generate(START,25012.5,"broad",False)


def change_first(book, **changes):
    raw = book.model_dump()
    raw["members"][0].update(changes)
    return Universe(**raw)


def fixture(root, scenario="fresh"):
    db = Store(root)
    anchor = snapshots.publish(db,SyntheticChain(),"weekly",scenario)
    return db, api.Request(anchor=anchor.id,late=False)


def test_matched_move_and_sector_conservation():
    for shape, counts, sign in [("broad",(42,8),1), ("concentrated",(8,42),-1)]:
        source = generate(START,25012.5,shape,False)
        r = breadth.analyze(source)
        t = r.total
        assert (t.advances,t.declines) == counts and t.unchanged == 0
        assert t.net_fraction == sign*.68 and sign*t.equal_return>0
        assert t.weighted_net == pytest.approx(.808 if sign>0 else -.008)
        assert t.ratio == counts[0]/counts[1]
        assert t.weighted_return == pytest.approx(.005,abs=1e-14)
        assert r.index_return == pytest.approx(.005,abs=1e-14) and abs(r.residual)<1e-14
        assert r.participation == ("confirms" if sign>0 else "contradicts")
        assert sum(s.contribution for s in r.sectors) == pytest.approx(t.contribution)
        assert sum(s.advances for s in r.sectors) == t.advances
        assert sum(s.weight*s.weighted_return for s in r.sectors) == pytest.approx(t.contribution)
        assert r.top_eight_weight == .496 and r.cash_yield == pytest.approx(.065*.5/500)
        returns = np.array([m.prints[-1].price/m.start_price-1 for m in source.members])
        weights = np.array([.1,.085,.075,.065,.055,.045,.04,.031]+[.012]*42)
        assert r.weight_hhi == pytest.approx(weights@weights)
        assert t.dispersion == pytest.approx(np.std(returns))
        assert t.weighted_dispersion == pytest.approx(np.linalg.norm((returns-.005)*np.sqrt(weights)))
        parts = np.abs(weights*returns)
        assert r.top_eight_gross_share == pytest.approx(parts[:8].sum()/parts.sum())
        assert r.history[-1].contribution == t.contribution


def test_print_weighting_ties_and_no_declines():
    src = inputs()
    m = src.members[0]
    trades = tuple(p.model_copy(update={"price":100. if p.sequence<20 else 101.,
                                        "quantity":10 if p.sequence<20 else 90}) for p in m.prints)
    one = breadth.analyze(change_first(src,prints=trades)).members[0]
    assert one.vwap == 100.5 and one.mean_close == 100.2
    assert one.volume == 180 and one.relative_volume == 1.8 and one.high and not one.low
    assert one.above_vwap and one.above_mean
    constant = tuple(t.model_copy(update={"price":100.}) for t in trades)
    flat = breadth.analyze(change_first(src, prints=constant)).members[0]
    assert not any([flat.high,flat.low,flat.above_vwap,flat.above_mean])
    group = breadth.summarize("TIE",[flat,one])
    assert group.ratio is None and group.unchanged == group.advances == 1
    assert group.net_fraction == .5 and group.weighted_net == .5


def test_no_reweighting_or_future_revision():
    original = breadth.analyze(inputs())
    gap = breadth.analyze(generate(START,25012.5,"broad",True))
    assert gap.total.observed == 49 and gap.total.covered == .9
    assert gap.history[:-1] == original.history[:-1] and gap.history[-1].covered == .9
    assert gap.members[1:] == original.members[1:]
    assert gap.members[0].contribution is gap.members[0].change is gap.members[0].vwap is None
    assert gap.residual == pytest.approx(original.members[0].contribution)
    assert gap.unobserved_weight == .1 and gap.participation == "incomplete"
    assert gap.total.weighted_return is gap.total.dispersion is gap.total.ratio is gap.top_eight_gross_share is None
    assert [g.name for g in gap.sectors if g.net_fraction is None] == ["FINANCE"]
    src = inputs()
    trades = src.members[0].prints
    different = change_first(src,prints=trades[:-1]+(trades[-1].model_copy(update={"price":102.}),))
    assert breadth.analyze(different).history[:-1] == original.history[:-1]
    late = trades[11].model_copy(update={"received":START})
    revised = breadth.analyze(change_first(src,prints=trades[:11]+(late,)+trades[12:]))
    assert revised.history[0].covered == .9 and revised.history[-1] == original.history[-1]
    assert breadth.analyze(change_first(src,prints=trades[1:])).members[0].reason == "missing_prior"


def test_membership_and_receipt_checks():
    src = inputs()
    trades = src.members[0].prints
    invalid = [dict(known=START),dict(valid_from=START),dict(valid_until=START),
               dict(symbol=src.members[1].symbol),dict(float_shares=0),dict(start_price=125.),
               dict(prints=trades[::-1]),dict(prints=trades[:-1]+(trades[0],))]
    for change in (dict(received=START+timedelta(seconds=1)),dict(event=START),dict(received=START-timedelta(minutes=3))):
        invalid.append(dict(prints=trades[:-1]+(trades[-1].model_copy(update=change),)))
    for kwargs in invalid:
        with pytest.raises(ValueError):
            change_first(src,**kwargs)


def test_immutable_pair_and_independent_process(tmp_path,monkeypatch):
    db, req = fixture(tmp_path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pair = list(pool.map(lambda _: api.create(db,req),range(2)))
    assert pair[0] == pair[1] and len(db.list(api.KIND)) == 1
    key = pair[0].id
    restored = Store(tmp_path)
    assert api.read(restored,key) == pair[0]
    raw = api.export(restored,key)
    assert api.replay(raw).id == key
    path = tmp_path/"members.json"
    path.write_bytes(raw)
    run = subprocess.check_output([sys.executable,"-B","-m","monument.participation",str(path)])
    assert json.loads(run)["advances"] == [42,8]
    with pytest.raises(ValueError):
        api.replay(raw+b" ")
    for attempt in ("result","input","source"):
        saved = json.loads(raw)
        case = saved["body"]["cases"][0]
        if attempt=="result":
            case["result"]["total"]["advances"] -= 1
        elif attempt=="input":
            case["inputs"]["members"][0]["prints"][0]["quantity"] += 10
        else:
            saved["body"]["source"] = "a"*64
        saved["id"] = digest(dict(kind=api.KIND,body=saved["body"]))
        with pytest.raises(ValueError):
            api.replay(canonical(saved).encode())
    monkeypatch.setattr(api,"INSTALLED","f"*64)
    with pytest.raises(ValueError):
        api.export(db,key)


def test_guarded_local_routes_and_storage_failure(tmp_path,monkeypatch):
    db, req = fixture(tmp_path)
    monkeypatch.setattr(flagship_api,"_store",db)
    monkeypatch.setenv("Q_ENGINE_TOKEN","synthetic-breadth-token")
    client = TestClient(flagship_api.app)
    base = "/api/research/monument/breadth"
    body = req.model_dump()
    assert client.post(base,json=body).status_code == 403
    client.headers["x-q-engine-token"] = "synthetic-breadth-token"
    for change in (dict(late=1),dict(anchor="X"),dict(orders=True),dict(members=[]),dict(prices=[])):
        assert client.post(base,json={**body,**change}).status_code == 422
    assert client.get(base+"/"+"0"*64).status_code == 404
    _, stale = fixture(tmp_path,"stale")
    assert client.post(base,json=stale.model_dump()).status_code == 409
    view = client.post(base,json=body).json()
    url = base+"/"+view["id"]
    assert client.get(url).json() == view
    assert view["body"]["execution"] == "disabled" and view["body"]["signal"] == "NO SIGNAL"
    assert b"synthetic-breadth-token" not in client.get(url+"/export").content
    monkeypatch.setattr(db,"put",lambda *_: (_ for _ in ()).throw(OSError("private failure")))
    failed = client.post(base,json=body)
    assert failed.status_code==503 and "private failure" not in failed.text
