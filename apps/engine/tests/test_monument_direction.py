"""Timing, isolation, price, numerical, persistence and API checks for the research-only study."""
from datetime import timedelta
import json
from math import log
import subprocess
import sys

from fastapi.testclient import TestClient
import numpy as np
import pytest

import flagship_api
from data import direction_panel as data
from evidence.storage import Store, canonical, digest
from monument import direction as api, direction_model as model, direction_scores as scores


@pytest.fixture(scope="module")
def base():
    return api.compute(api.Request(window="rolling",scenario="complete"))


def test_clocks_universe_and_boundary(base):
    p = base.panels[159]
    assert [model.label(100,x) for x in [99.79,99.8,100,100.2,100.21]] == [0,1,1,1,2]
    assert p.expiry-p.end==timedelta(days=3)
    for update in [dict(received=p.end+timedelta(seconds=1)),dict(expiry=p.end),
                   dict(stocks=p.stocks[1:]),dict(high=p.low),dict(call=1.),dict(ce_oi=0)]:
        with pytest.raises(ValueError):
            data.Panel(**(p.model_dump()|update))
    assert base.known_from<base.effective_from<base.panels[0].event<base.panels[-1].end<base.effective_until
    assert sum(base.weights)==pytest.approx(1)
    assert len(set(base.members))==50


def test_matured_labels_and_explanations(base):
    for i,m in enumerate(base.study.matches):
        t = base.study.training[i//20]
        assert t.first==1+20*(i//20) and t.last-t.first==159
        assert t.through<=m.issue.origin.end<m.opening_time<m.issue.due
        assert m.issue.training==digest(t.model_dump(mode="json"))
        assert m.issue.due==base.panels[i+160].end
        for est,loss in zip(m.issue.estimates,m.losses,strict=True):
            p = est.probabilities
            assert sum(p)==pytest.approx(1,abs=1e-12)
            if est.terms:
                assert sum(est.terms)==pytest.approx(log(p[2]/p[0]),abs=1e-12)
            assert loss.brier==pytest.approx(1+sum(x*x for x in p)-2*p[m.actual])
    with pytest.raises(ValueError):
        scores.match(m.id,m.issue,base.panels[-2])
    assert base.study.summary[1].scores[7].paired.reason=="benchmark"


def test_delays_do_not_change_earlier_arms(base):
    late = api.compute(api.Request(window="rolling",scenario="late"))
    for a,b in zip(base.study.matches,late.study.matches,strict=True):
        assert a.actual==b.actual and a.options==b.options
        n = b.issue.origin.number
        for first,second in zip(a.issue.estimates,b.issue.estimates,strict=True):
            cols = model.COLUMNS.get(second.model,())
            if "stock_basis" not in cols and "stock_iv" not in cols:
                assert first==second
            missing = ("stock_basis" in cols and n%13==0) or ("stock_iv" in cols and n%8==0)
            assert second.reason==("missing_feature" if missing else None)
    for summary in late.study.summary:
        assert 60<=summary.common<80
        assert summary.scores[13].paired.reason=="nonconsecutive"
        assert summary.scores[13].paired.hac is None
        for s in summary.scores:
            assert s.abstained+s.excluded+s.cases==summary.common
            assert s.gross_paise>=s.net_paise[0]>=s.net_paise[1]>=s.net_paise[2]


def test_missing_training_and_solver(base,monkeypatch):
    row = base.study.matches[0].issue.origin
    assert model.fit("M0",[row]*59,[0]*59).reason=="insufficient_training"
    assert model.fit("M0",[row]*60,[0,1,2]*20).reason=="constant_feature"
    assert model.gaussian("iv",0,0).reason=="zero_variance"
    monkeypatch.setattr(model,"solve",lambda *_: (_ for _ in ()).throw(np.linalg.LinAlgError()))
    origins = [m.issue.origin for m in base.study.matches[:80]]
    assert model.fit("M5",origins,[i%3 for i in range(80)]).reason=="solver_failed"
    with pytest.raises(ValueError):
        model.predict(origins[:3],base.study.training[1])


def test_fixed_case_costs_depth_and_cash():
    assert scores.side_for((.25,.25,.5))=="CE" and scores.side_for((.5,.25,.25))=="PE"
    assert scores.side_for((.48,.04,.48)) is None and scores.side_for(None) is None
    for side,close in (("CE",25060.),("PE",24940.)):
        x = scores.mark(side,25000.,25010.,close,.01,50)
        assert x.intrinsic_paise==300000
        for i,ask in enumerate(x.ask_paise,1):
            assert ask%5==0 and 0<=ask-x.fair*(100+i)<5
            assert x.net_paise[i-1]==300000-ask*50-i*2000
        shallow = scores.mark(side,25000.,25010.,close,.01,49)
        assert shallow.reason=="depth" and shallow.net_paise==(0,0,0)
    assert scores.mark("CE",25000.,30000.,30000.,.01,100).reason=="budget"


def test_freeze_interruption_and_future_perturbation(base,monkeypatch,tmp_path):
    store = Store(tmp_path)
    req = api.Request(window="rolling",scenario="complete")
    def stop():
        for panel in base.panels[:165]:
            yield panel
        assert len(store.list(api.PROTOCOL))==1
        frozen = {r["id"] for r in store.list(api.PREDICTION)}
        assert frozen=={m.id for m in base.study.matches[:6]}  # origins 160 through 165 inclusive
        raise OSError("Interrupted")
    monkeypatch.setattr(data,"generate",lambda _:stop())
    with pytest.raises(OSError):
        api.create(store,req)
    assert not store.list(api.KIND)
    panels = list(base.panels)
    p = panels[243]
    panels[243] = p.model_copy(update={"ce_oi":p.ce_oi+1000})
    monkeypatch.setattr(data,"generate",lambda _:iter(panels))
    changed = api.compute(req,store)
    assert changed.study.matches[:84]==base.study.matches[:84]
    assert changed.study.matches[84].issue.estimates[7]==base.study.matches[84].issue.estimates[7]
    assert changed.study.matches[84].issue.estimates[9]!=base.study.matches[84].issue.estimates[9]
    assert changed.study.matches[84].id!=base.study.matches[84].id


def test_route_and_replay(tmp_path,monkeypatch):
    db = Store(tmp_path)
    monkeypatch.setattr(flagship_api,"_store",db)
    monkeypatch.setenv("Q_ENGINE_TOKEN","private-test-direction")
    client = TestClient(flagship_api.app)
    route = "/api/research/monument/direction"
    task = dict(window="expanding",scenario="late")
    assert client.post(route,json=task).status_code==403
    client.headers["x-q-engine-token"]="private-test-direction"
    for edit in [dict(orders=True),dict(scenario="live"),dict(seed=4),dict(window=120),dict(panels=[])]:
        assert client.post(route,json=task|edit).status_code==422
    assert client.get(route+"/"+"0"*64).status_code==404
    view = client.post(route,json=task).json()
    url = route+"/"+view["id"]
    assert client.get(url).json()==view and view["body"]["execution"]=="disabled"
    raw = client.get(url+"/export").content
    assert b"private-test-direction" not in raw
    path = tmp_path/"direction.json"
    path.write_bytes(raw)
    result = json.loads(subprocess.check_output([sys.executable,"-B","-m","monument.direction",str(path)]))
    assert result["id"]==view["id"] and result["verified"] and result["issues"]==160
    bad = json.loads(raw)
    bad["body"]["study"]["matches"][0]["actual"]=4
    bad["id"]=digest(dict(kind=api.KIND,body=bad["body"]))
    for blob in [canonical(bad).encode(),b"{}",b"[]",b"x"*(api.LIMIT+1)]:
        with pytest.raises(ValueError):
            api.replay(blob)
    monkeypatch.setattr(db,"put",lambda *_: (_ for _ in ()).throw(OSError("private-path")))
    response = client.post(route,json=task)
    assert response.status_code==503 and "private-path" not in response.text
