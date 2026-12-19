"""Causal signal inputs, missing evidence and hand-calculated manual examples."""
from datetime import datetime, timedelta, timezone
import json
from math import exp, sqrt, tanh
import subprocess
import sys

from fastapi.testclient import TestClient
import numpy as np
import pytest

import flagship_api
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical
from monument import attribution as a, forecast, forecasts, snapshots, tape

DEFAULTS = dict(weights=[25, 25, 20, 15, 15], example=[80, 70, 30, 60, 50])


def fixture(root):
    db = Store(root)
    anchor = snapshots.publish(db, SyntheticChain(), "weekly", "fresh")
    frame = tape.create(db, tape.Request(anchor=anchor.id, contract="NIFTY-20261218-25000-CE", latency="delayed"))
    book = forecasts.create(db, forecasts.Request(tape=frame.id, minute=30, gap=False))
    return db, book.id


def path(prices):
    start = datetime(2026, 12, 14, 5, 6, tzinfo=timezone.utc)
    result = []
    for i, price in enumerate(prices):
        end = start+i*forecast.MINUTE
        result.append(forecast.Close(end=end, event=end-timedelta(seconds=15) if price else None,
                                     received=end-timedelta(seconds=14) if price else None, spot=price))
    return tuple(result)


def test_manual_net_and_conflict():
    basic = a.combine(DEFAULTS["weights"], [.8, .7, .3, .6, .5], [None]*5)
    assert basic.score == basic.adjusted == .6 and basic.agreement == 1
    assert [t.contribution for t in basic.terms] == [.2, .175, .06, .09, .075]
    assert basic == a.combine([50,50,40,30,30], [.8,.7,.3,.6,.5], [None]*5)
    for sign in (-1,1):
        r = a.combine([3,1,0,0,0], [sign,-sign,0,0,0], [None]*5)
        assert r.agreement == .5 and r.score == sign*.5 and r.adjusted == sign*.25
        r = a.combine([1]*5, [.2*sign]*5, [None]*5)
        assert r.band == ("negative" if sign < 0 else "positive")
    for vector in ([0]*5, [1,-1,1,-1,0]):
        r = a.combine([1]*5, vector, [None]*5)
        assert r.band == "mixed" and r.adjusted == r.score == r.agreement == 0


def test_missing_even_with_zero_weight():
    missing = a.combine([1,0,0,0,0], [1,None,0,0,0], [None,"missing",None,None,None])
    assert missing.coverage == 1 and missing.terms[1].contribution is None
    assert missing.score is missing.agreement is missing.adjusted is None and missing.band == "unavailable"
    with pytest.raises(ValueError):
        a.combine([0]*5, [1]*5, [None]*5)
    with pytest.raises(ValueError):
        a.combine([1]*5, [1.01]*5, [None]*5)


def test_prior_scale_and_trend():
    p = [100*exp(.001*i) for i in range(26)]
    row = a.observe(path(p))
    assert row.simple == pytest.approx(exp(.005)-1)
    assert row.change == pytest.approx(.005)
    assert row.slope == pytest.approx(.001)
    assert row.scale == pytest.approx(.001*sqrt(5))
    assert row.momentum == pytest.approx(tanh(sqrt(5)))
    p[-1] *= .99
    altered = a.observe(path(p))
    assert altered.scale == row.scale and altered.momentum < 0
    assert altered.slope == pytest.approx(np.polyfit(range(6), np.log(p[-6:]), 1)[0])
    assert a.observe(path(p[:25])).reason == "warmup"
    assert a.observe(path([100.]*26)).reason == "zero_variance"
    assert a.observe(path(p[:-1]+[200.])).reason == "outside_domain"
    p[5] = None
    gap = a.observe(path(p))
    assert gap.reason == "missing_close" and gap.scale is gap.momentum is None and gap.simple is not None
    p[-2] = None
    assert a.observe(path(p)).slope is None


def test_chronology_persistence_and_replay(tmp_path):
    db, book = fixture(tmp_path)
    req = a.Request(book=book, **DEFAULTS)
    result = a.create(db, req)
    assert result.body.replay.coverage == .25 and result.body.replay.score is None
    assert result.body.illustrative.score == .6 and result.body.signal == "NO SIGNAL"
    stored = forecasts.verified(db, book)
    short = forecasts.create(db, stored.request.model_copy(update={"minute":26}))
    early = a.create(db, a.Request(book=short.id, **DEFAULTS))
    assert result.body.history[:26] == early.body.history
    interrupted = forecasts.create(db, stored.request.model_copy(update={"gap":True}))
    gap = a.create(db, a.Request(book=interrupted.id, **DEFAULTS))
    assert gap.body.replay.coverage == 0 and gap.body.history[-1].reason == "missing_close"
    other = a.create(db, a.Request(book=book, example=[99]*5, weights=[0,0,0,0,1]))
    assert other.id != result.id and other.body.history == result.body.history
    frozen = forecasts.export(db, book)
    data = a.export(Store(tmp_path), result.id)
    assert a.replay(data, frozen) == result
    rejected = forecasts.review(db, book, forecasts.Reveal(advance=60))
    with pytest.raises(ValueError):
        a.replay(data, forecasts.export(db, rejected.id))
    original = tmp_path/"signals.json"
    source = tmp_path/"forecast.json"
    original.write_bytes(data)
    source.write_bytes(frozen)
    assert json.loads(subprocess.check_output([sys.executable, "-B", "-m", "monument.attribution",
                                                str(original), str(source)]))["id"] == result.id
    fake = db.get(result.id,a.KIND)
    fake["history"][-1]["scale"] *= 2
    key = db.put(a.KIND,fake)
    with pytest.raises(ValueError):
        a.export(db, key)
    with pytest.raises(ValueError):
        a.replay(canonical(dict(id=key,body=fake)).encode(), frozen)


def test_api_is_closed(tmp_path, monkeypatch):
    db, book = fixture(tmp_path)
    monkeypatch.setattr(flagship_api, "_store", db)
    monkeypatch.setenv("Q_ENGINE_TOKEN", "fixture-attribution-token")
    api = TestClient(flagship_api.app)
    url = "/api/research/monument/attributions"
    req = dict(book=book, **DEFAULTS)
    assert api.post(url,json=req).status_code == 403
    api.headers["x-q-engine-token"]="fixture-attribution-token"
    for bad in (dict(weights=[0]*5),dict(weights=[-1]*5),dict(weights=[True]*5),dict(example=[101]*5),
                dict(example=[.7]*5),dict(example=[None]*6),dict(order=True),dict(minute=12)):
        assert api.post(url,json={**req, **bad}).status_code == 422
    assert api.post(url,json={**req, "book":"0"*64}).status_code == 404
    result = api.post(url,json=req).json()
    saved = api.get(url+"/"+result["id"]+"/export")
    assert saved.json() == result and b"fixture-attribution-token" not in saved.content
    assert result["body"]["execution"] == "disabled"
    monkeypatch.setattr(db, "put", lambda *_: (_ for _ in ()).throw(OSError("private write failure")))
    failed = api.post(url,json=req)
    assert failed.status_code == 503 and "private write" not in failed.text
