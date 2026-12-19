"""One-session volatility forecast chronology, failed fits and independent numerical tests."""
from datetime import timedelta
import json
from math import log, sqrt
import subprocess
import sys

from fastapi.testclient import TestClient
import numpy as np
import pytest

import flagship_api
from data import variance_sessions as source
from evidence.storage import Store,canonical,digest
from monument import session_variance as model,variance as api,variance_scores as scores


@pytest.fixture(scope="module")
def days():
    return tuple(source.generate("complete"))


def run(days,window="rolling",save=lambda _:None):
    return model.issue_days(days,window,"a"*64,"b"*64,save)


@pytest.fixture(scope="module")
def rolling(days):
    return run(days)


def test_session_clocks_and_premiums(days):
    d=days[4]
    assert d.end.weekday()==4 and d.calls[1].expiry-d.end==timedelta(days=3)
    assert len(d.marks)==26 and d.marks[-1]-d.marks[0]==timedelta(minutes=375)
    for key,wrong in (("end",days[5].end),("event",d.received+timedelta(seconds=1)),
                      ("marks",d.marks[::-1]),("calls",d.calls[::-1]),
                      ("quote_event",d.end-timedelta(seconds=5)),
                      ("quote_received",(None,)+d.quote_received[1:]),
                      ("quote_received",(d.end+timedelta(seconds=1),)+d.quote_received[1:])):
        data=d.model_dump()
        data[key]=wrong
        with pytest.raises(ValueError):
            source.Session(**data)
    with pytest.raises(ValueError):
        run(days[:4]+days[5:6])
    broken=d.model_copy(update={"members":(10.,)+d.members[1:]})
    with pytest.raises(ValueError):
        run(days[:4]+(broken,))


def test_frozen_before_next_yield_and_no_future_leak(days,rolling):
    rows,_,issues=rolling
    persisted=[]
    def stream():
        for d in days:
            if d.number>160:
                assert len(persisted)==d.number-160 and persisted[-1].due==d.end
            if d.number==245:
                yield d.model_copy(update={"index":d.index[:1]+(d.index[1]*1.01,)+d.index[2:]})
            else:
                yield d
    changed,_,pred=run(stream(),save=persisted.append)
    assert len(persisted)==160 and issues[:85]==pred[:85] and pred[85]!=issues[85]
    assert changed[:244]==rows[:244] and changed[244].rv!=rows[244].rv
    with pytest.raises(ValueError):
        scores.match("d"*64,issues[0],rows[159])
    with pytest.raises(ValueError):
        scores.match("d"*64,issues[0],rows[161])


def test_filters_and_targets_by_hand(days,rolling):
    rows,formations,issues=rolling
    assert [f.first for f in formations]==list(range(1,142,20))
    assert all(f.last-f.first==159 for f in formations)
    for i,d in enumerate(days):
        logs=np.log(np.asarray(d.index[1:])/d.index[:-1])
        assert rows[i].rv==pytest.approx(logs@logs,abs=1e-14)
        assert rows[i].overnight==pytest.approx(logs[0]**2,abs=1e-14)
        if i>=60:
            assert rows[i].high==bool(rows[i].rv>np.median([o.rv for o in rows[i-60:i]]))
    for k,f in enumerate(formations):
        sq=np.array([r.squared for r in rows[f.first-1:f.last]])
        e=sq[:5].mean()
        for v in sq[5:]:
            e=.94*e+.06*v
        g=f.garch
        assert g.omega>0 and 0<=g.alpha+g.beta<1
        h=sq.mean()
        for v in sq:
            h=g.omega+g.alpha*v+g.beta*h
        for i in range(20):
            row=issues[k*20+i]
            obs=row.observation
            assert f.through<=row.issued<row.due
            estimates={m.model:m.variance for m in row.estimates}
            rv=np.array([r.rv for r in rows[obs.number-22:obs.number]])
            assert obs.month==pytest.approx(rv.mean()) and obs.week==pytest.approx(rv[-5:].mean())
            assert estimates["ewma"]==pytest.approx(e,abs=1e-16)
            assert estimates["garch"]==pytest.approx(h,abs=1e-16)
            assert estimates["last"]==obs.rv and estimates["historical"]==obs.month
            assert estimates["iv"]==obs.implied
            for item in row.estimates:
                if item.reason:
                    assert item.variance is item.sigma is None
                else:
                    assert item.sigma==sqrt(item.variance)
            actual=rows[obs.number]
            m=scores.match("a"*64,row,actual)
            assert m.losses[2].qlike==pytest.approx(log(e)+actual.rv/e)
            e=.94*e+.06*actual.squared
            h=g.omega+g.alpha*actual.squared+g.beta*h


def test_har_training_only_and_walk_windows(days,rolling):
    rows,formations,issues=rolling
    _,expanding,other=run(days,"expanding")
    assert all(f.first==1 for f in expanding) and formations[0]==expanding[0]
    assert issues[0].estimates==other[0].estimates and issues[20].estimates!=other[20].estimates
    for k,f in enumerate(formations):
        train=rows[f.first-1:f.last]
        X=np.array([[1,o.rv,o.week,o.month] for o in train[21:-1]])
        y=np.array([o.rv for o in train[22:]])
        coef=np.linalg.lstsq(X,y,rcond=None)[0]
        fit=f.fits[0]
        assert fit.samples==138
        np.testing.assert_allclose(fit.means,X[:,1:].mean(axis=0))
        for p in issues[k*20:k*20+20]:
            o=p.observation
            expected=coef@[1,o.rv,o.week,o.month]
            assert p.estimates[4].variance==pytest.approx(expected,abs=1e-12)


def test_failed_models_keep_reason_and_other_estimates(rolling,monkeypatch):
    rows,_,_=rolling
    assert model.regression("har",rows[:69]).reason=="insufficient_history"
    flat=[o.model_copy(update={"week":.001}) for o in rows[:160]]
    assert model.regression("har",flat).reason=="constant_feature"
    duplicate=[o.model_copy(update={"week":o.rv}) for o in rows[:160]]
    assert model.regression("har",duplicate).reason=="singular_design"
    for v in (None,0.,-1.,1e-17,float("nan"),float("inf")):
        assert model.estimate("har",v).reason=="outside_variance_domain"
    monkeypatch.setattr(model,"fit_variance",lambda _:dict(omega=.1,alpha=.9,beta=.12,next_variance=.1,
                                                          target=.1,formation_qlike=0.))
    fit,e,g=model.form(flat,"rolling")
    values={m.model:m for m in model.predict(flat[-1],fit,e,g)}
    assert g is None and values["garch"].reason=="garch_fit_failed"
    assert values["har"].reason=="constant_feature" and values["ewma"].variance==e
    def fail(_):
        raise ValueError("failed")
    monkeypatch.setattr(model,"fit_variance",fail)
    assert model.form(flat,"rolling")[0].garch is None


def test_coverage_and_inference_on_actual_pairs(rolling):
    rows,_,issues=rolling
    complete=[scores.match("a"*64,p,rows[160+i]) for i,p in enumerate(issues)]
    late,_,stress=run(source.generate("late"))
    interrupted=[scores.match("a"*64,p,late[160+i]) for i,p in enumerate(stress)]
    for a,b in zip(complete,interrupted,strict=True):
        obs=b.issue.observation
        assert a.realized==b.realized and a.issue.observation.implied==obs.implied
        if obs.number%8==0:
            assert not b.common and obs.missing==("SIM-01",) and obs.coverage==.9
            assert obs.rho is obs.divergence is obs.bracket_rho is None
            assert b.losses[8].qlike is None and b.losses[6].qlike is not None
    s=scores.summarize(interrupted,"reserved")
    assert s.matched==80 and s.common<=70
    assert s.scores[8].paired.reason=="nonconsecutive" and s.scores[8].paired.hac is None
    r=scores.summarize(complete,"reserved")
    assert r.matched==80 and r.scores[7].eligible==80
    d=np.array([m.losses[7].qlike-m.losses[2].qlike for m in complete[80:]])
    paired=r.scores[7].paired
    weights=np.maximum(0,1-np.abs(np.subtract.outer(np.arange(80),np.arange(80)))/6)
    centered=d-d.mean()
    half=1.959963984540054*sqrt(centered@weights@centered)/80
    np.testing.assert_allclose(paired.hac,[d.mean()-half,d.mean()+half],atol=1e-13)
    assert paired.adjusted>=paired.p_value and paired.block5!=paired.block10
    assert scores.compare(complete[:12],1,2).reason=="short_sample"
    assert scores.compare(complete,2,2).reason=="benchmark"
    assert all(t.qlike is None for t in scores.summarize([],"reserved").scores)


def test_interrupted_publication_and_retry(tmp_path,monkeypatch):
    db=Store(tmp_path)
    req=api.Request(window="rolling",scenario="complete")
    put=db.put
    def interrupt(kind,data):
        if kind==api.PREDICTION and data["observation"]["number"]==165:
            raise OSError("disk unavailable")
        return put(kind,data)
    monkeypatch.setattr(db,"put",interrupt)
    with pytest.raises(OSError):
        api.create(db,req)
    assert len(db.list(api.PROTOCOL))==1 and len(db.list(api.PREDICTION))==5 and db.list(api.KIND)==[]
    saved=api.create(Store(tmp_path),req)
    assert len(db.list(api.PREDICTION))==160
    raw=api.export(db,saved.id)
    path=tmp_path/"variance.json"
    path.write_bytes(raw)
    out=json.loads(subprocess.check_output([sys.executable,"-B","-m","monument.variance",str(path)]))
    assert out["id"]==saved.id and out["verified"] and out["issues"]==160
    with pytest.raises(ValueError):
        api.replay(raw+b" ")
    for field in ["source","premium","loss","future","window"]:
        changed=json.loads(raw)
        b=changed["body"]
        trial=b["study"]
        if field=="source":trial["source"]="e"*64
        if field=="premium":b["days"][0]["calls"][0]["mid"][1]+=.00001
        if field=="loss":trial["summary"][1]["scores"][0]["qlike"]+=.001
        if field=="future":trial["matches"][0]["issue"]["due"]=trial["matches"][1]["issue"]["due"]
        if field=="window":trial["request"]["window"]="expanding"
        changed["id"]=digest(dict(kind=api.KIND,body=b))
        with pytest.raises(ValueError):
            api.replay(canonical(changed).encode())


def test_scoped_route_and_storage_failure(tmp_path,monkeypatch):
    db=Store(tmp_path)
    monkeypatch.setattr(flagship_api,"_store",db)
    monkeypatch.setenv("Q_ENGINE_TOKEN","private-test-variance")
    client=TestClient(flagship_api.app)
    route="/api/research/monument/variance"
    data=dict(window="expanding",scenario="late")
    assert client.post(route,json=data).status_code==403
    client.headers["x-q-engine-token"]="private-test-variance"
    for edit in (dict(orders=True),dict(window=120),dict(scenario="live"),dict(days=[]),dict(seed=8)):
        assert client.post(route,json={**data,**edit}).status_code==422
    assert client.get(route+"/"+"0"*64).status_code==404
    view=client.post(route,json=data).json()
    stored=route+"/"+view["id"]
    assert client.get(stored).json()==view and view["body"]["execution"]=="disabled"
    result=client.get(stored+"/export")
    assert b"private-test-variance" not in result.content and api.replay(result.content).body.study.signal=="NO SIGNAL"
    monkeypatch.setattr(db,"put",lambda *_: (_ for _ in ()).throw(OSError("private-path")))
    failed=client.post(route,json=data)
    assert failed.status_code==503 and "private-path" not in failed.text
