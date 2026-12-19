"""Independent identities, stress clocks, replay and API boundaries for the ATM proxy."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
from math import sqrt
import subprocess
import sys

from fastapi.testclient import TestClient
import numpy as np
import pytest

import flagship_api
from data import correlation_panel as cp, synthetic_breadth
from data.synthetic_chain import START, SyntheticChain
from evidence.storage import Store, canonical, digest
from monument import correlation as api, dependence as risk, implied_dependence as iv, snapshots


def settings(n=50, rho=4000, vol=25):
    return risk.Simulation(names=n,volatility_pct=vol,rho_bp=rho)


def panel(stress="base", shape="broad"):
    u = synthetic_breadth.generate(START,25012.5,shape,stress=="late")
    return cp.generate(u,.06,stress)


def fixture(path, scenario="fresh"):
    db = Store(path)
    key = snapshots.publish(db,SyntheticChain(),"weekly",scenario).id
    return db,api.Request(anchor=key,stress="base",shape="broad",shrink=False,simulation=settings())


def test_equal_stock_limits_and_curve():
    for n,rho,expected in [(1,None,.25),(50,None,0.),(2,-10000,0.),(50,10000,.25),
                           (50,0,.25/sqrt(50)),(50,4000,.1604680653588121),(3,-5000,0.)]:
        curve = risk.simulate(settings(n,rho))
        assert curve.sigma==pytest.approx(expected,abs=1e-14)
        if n==1:
            assert curve.lower is curve.rho is None and not curve.sensitivity
            continue
        assert len(curve.sensitivity)==101
        for r,s in curve.sensitivity:
            w = np.ones(n)/n
            cov = .25**2*((1-r)*np.eye(n)+r*np.ones((n,n)))
            assert abs(s*s-w@cov@w)<1e-14
    assert risk.simulate(settings(100,10000,0)).sigma==0.
    for args in [(1,0),(50,-205),(0,None),(3,-5001),(True,None),(201,0),(10,10001)]:
        with pytest.raises(ValueError):
            settings(*args)


@pytest.mark.parametrize("shrink",[False,True])
def test_unequal_weights_time_series_and_matched_pairs(shrink):
    p = panel(shape="concentrated")
    last = tuple(api.analyze(p,shrink))[-1]
    w = np.array([a.weight for a in p.assets])
    prices = np.array([[a.price for a in h.values] for h in p.history[-21:]])
    r = np.diff(prices,axis=0)/prices[:-1]
    cov = np.cov(r.T,ddof=1)
    v = last.risk
    assert v.direct_sample_variance==pytest.approx(np.var(r@w,ddof=1),abs=1e-17)
    if shrink:
        cov = .75*cov+.25*np.diag(cov.diagonal())
    assert v.variance==pytest.approx(w@cov@w,abs=1e-17)
    assert v.diagonal+v.cross==pytest.approx(v.variance,abs=1e-17)
    assert v.rank==(50 if shrink else 19)
    assert v.min_eigenvalue==pytest.approx(.25 if shrink else 0,abs=1e-10)
    corr = cov/np.sqrt(np.outer(np.diag(cov),np.diag(cov)))
    np.testing.assert_allclose(last.matrix.correlation,corr,atol=1e-12)
    total = prices[-1]/prices[0]-1
    assert v.return_dispersion==pytest.approx(np.sqrt(w@((total-w@total)**2)))
    assert len(v.sectors)==5
    for term in last.terms:
        exposures = w*np.array([t[1] for t in term.stock_ivs])
        pair = np.outer(exposures,exposures)
        np.fill_diagonal(pair,0)
        assert term.matched_realized==pytest.approx(np.average(corr,weights=pair))
        assert term.spread==pytest.approx(term.implied-term.matched_realized)
        assert term.index_iv[1]**2==pytest.approx(exposures@exposures+term.implied*pair.sum())
        assert term.bid_scenario<term.raw<term.ask_scenario and term.equal_weight!=term.raw
        assert sum(t.weight*t.average_iv for t in term.sectors)==pytest.approx(term.weighted_iv)


def test_matrix_and_proxy_boundaries():
    w = np.array([.9,.1])
    vol = np.array([.2,.2])
    assert iv.proxy(w,vol,0.)[-1]==("impossible_variance","outside_range","non_psd_uniform")
    assert iv.proxy(w,vol,.2)[3]==pytest.approx(1)
    assert iv.proxy(w,np.zeros(2),.1)[3:]==(None,("small_denominator",))
    # Feasible for unequal correlations, invalid as a common correlation.
    assert iv.proxy(np.array([.48,.27,.25]),np.ones(3),.01)[-1]==("non_psd_uniform",)
    assert not risk.spectrum(np.array([[1.,2.],[2.,1.]]))[2]
    with pytest.raises(ValueError):
        risk.spectrum(np.array([[1.,.2],[0.,1.]]))
    assets = panel().assets
    flat = np.ones((21,50))
    assert risk.realized(assets,flat,False)[0].reason=="zero_variance"
    flat[7,2] = np.nan
    s,m = risk.realized(assets,flat,False)
    assert m is None and s.missing==("SIM-03",) and s.coverage==.925
    for weights in [w*.9,np.array([-.1,1.1])]:
        with pytest.raises(ValueError):
            iv.proxy(weights,vol,.1)


def test_brackets_and_quote_rules():
    p = panel()
    b = p.books[-1]
    q = b.calls[0]
    mid = iv.invert_atm(q,START,b.spot,.06)[0][1]
    assert mid==pytest.approx(.159,abs=1e-13)
    for changes,reason in [
        (dict(received=START+timedelta(microseconds=1)),"clock"),
        (dict(received=q.event-timedelta(microseconds=1)),"clock"),
        (dict(event=START-timedelta(seconds=3.001)),"stale"),
        (dict(size=0),"liquidity"),(dict(ask=q.bid*.99),"liquidity"),
        (dict(bid=-1.),"liquidity"),(dict(ask=q.bid*2),"liquidity"),
        (dict(forward=q.forward+1),"forward"),(dict(strike=q.forward+1),"forward"),
        (dict(bid=b.spot,ask=b.spot),"bounds")]:
        assert iv.invert_atm(q.model_copy(update=changes),START,b.spot,.06)==(None,reason)
    ref = sqrt((.2**2*5+.4**2*15)/20)
    assert iv.interpolate((.2,)*3,(.4,)*3,5,15,10)==pytest.approx((ref,)*3)
    for target in [1,5,15,16]:
        with pytest.raises(ValueError):
            iv.interpolate((.2,)*3,(.4,)*3,5,15,target)
    with pytest.raises(ValueError):
        iv.interpolate((.5,)*3,(.1,)*3,5,15,10)
    missing = b.model_copy(update=dict(calls=b.calls[1:]))
    near,interior,far = iv.analyze(p.assets,p.history[-1],missing,None)
    assert near.implied is interior.implied is None and far.implied is not None
    assert near.excluded[0].name=="INDEX" and near.observed==50 and near.coverage==1
    with pytest.raises(ValueError):
        iv.analyze(p.assets,p.history[-1],b.model_copy(update=dict(calls=b.calls+(q,))),None)


def test_causal_windows_coverage_and_impossible_variance():
    base = tuple(api.analyze(panel(),False))
    assert len(base)==6 and base[0].end==START-timedelta(minutes=5)
    for stress in ["stale","late","high_index"]:
        frames = tuple(api.analyze(panel(stress),False))
        assert frames[:-1]==base[:-1]
        final = frames[-1]
        if stress=="late":
            assert final.matrix is None and final.risk.coverage==.9 and final.risk.missing==("SIM-01",)
        else:
            assert final.risk==base[-1].risk and final.matrix==base[-1].matrix
        for t in final.terms:
            assert t.implied is t.spread is None
            if stress=="high_index":
                assert t.raw>1 and "impossible_variance" in t.flags and "non_psd_uniform" in t.flags
                assert t.bid_flags and t.ask_flags and t.equal_flags
            else:
                assert t.coverage==.9 and t.observed==49 and t.raw is t.stock_ivs[0] is None
                assert t.excluded[0].reason==("stale" if stress=="stale" else "missing")
                assert t.weighted_iv is t.matched_realized is None
    for field in ["received","event","end"]:
        src = panel().model_dump()
        clock = src["history"][7]
        (clock if field=="end" else clock["values"][0])[field]=START
        with pytest.raises(ValueError):
            cp.Panel(**src)


def test_saved_study_rebuild_and_resealed_edits(tmp_path,monkeypatch):
    db,req = fixture(tmp_path)
    with ThreadPoolExecutor(max_workers=2) as executor:
        a,b = executor.map(lambda _:api.create(db,req),range(2))
    assert a==b==api.read(Store(tmp_path),a.id) and len(db.list(api.KIND))==1
    raw = api.export(db,a.id)
    path = tmp_path/"study.json"
    path.write_bytes(raw)
    result = json.loads(subprocess.check_output([sys.executable,"-B","-m","monument.correlation",str(path)]))
    assert result["id"]==a.id and result["verified"] and result["sigma"]==a.body.curve.sigma
    for change in ("source","price","risk","quote","matrix","settings"):
        saved = json.loads(raw)
        body = saved["body"]
        study = body["study"]
        if change=="source": study["source"]="a"*64
        if change=="price": body["inputs"]["history"][0]["values"][0]["price"]+=.01
        if change=="risk": study["frames"][1]["terms"][0]["raw"]+=.001
        if change=="quote": body["inputs"]["books"][-1]["calls"][0]["ask"]+=.01
        if change=="matrix": study["frames"][2]["matrix"]["correlation"][1][2]=.123
        if change=="settings": study["request"]["shrink"]=True
        saved["id"] = digest(dict(kind=api.KIND,body=body))
        with pytest.raises(ValueError):
            api.replay(canonical(saved).encode())
    with pytest.raises(ValueError):
        api.replay(raw+b" ")
    monkeypatch.setattr(api,"INSTALLED","0"*64)
    with pytest.raises(ValueError):
        api.read(db,a.id)


def test_private_api_and_temporary_failure(tmp_path,monkeypatch):
    db,req = fixture(tmp_path)
    monkeypatch.setattr(flagship_api,"_store",db)
    monkeypatch.setenv("Q_ENGINE_TOKEN","test-correlation-local")
    client = TestClient(flagship_api.app)
    route = "/api/research/monument/correlation"
    data = req.model_dump()
    assert client.post(route,json=data).status_code==403
    client.headers["x-q-engine-token"]="test-correlation-local"
    for edit in [dict(orders=True),dict(shrink=1),dict(stress="live"),dict(shape="custom"),
                 dict(calls=[]),dict(simulation=dict(names=50,rho_bp=-205,volatility_pct=25))]:
        assert client.post(route,json={**data,**edit}).status_code==422
    assert client.get(route+"/"+"0"*64).status_code==404
    _,bad = fixture(tmp_path,"partial")
    assert client.post(route,json=bad.model_dump()).status_code==409
    saved = client.post(route,json=data).json()
    key = route+"/"+saved["id"]
    assert client.get(key).json()==saved
    raw = client.get(key+"/export").content
    assert b"test-correlation-local" not in raw
    assert api.replay(raw).body.study.signal=="NO SIGNAL" and saved["body"]["execution"]=="disabled"
    monkeypatch.setattr(db,"put",lambda *_: (_ for _ in ()).throw(OSError("test storage")))
    failed = client.post(route,json=data)
    assert failed.status_code==503 and "test storage" not in failed.text
