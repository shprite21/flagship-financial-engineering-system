"""Independent examples, temporal invariants and negative paths for the synthetic forecast clock."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import math
import subprocess
import sys

from fastapi.testclient import TestClient
import numpy as np
import pytest
from scipy.stats import norm

import flagship_api
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical
from monument import forecast as f, forecasts as service, snapshots, tape


def series(n):
    rows = []
    for i in range(n):
        end = datetime(2026, 12, 14, 5, 6, tzinfo=timezone.utc) + i*f.MINUTE
        rows.append(f.Close(end=end, event=end-timedelta(seconds=15),
                            received=end-timedelta(seconds=14), spot=100. + .01*(i % 7) - .003*i))
    return tuple(rows)


def fixture(root, minute=30, gap=False):
    db = Store(root)
    anchor = snapshots.publish(db, SyntheticChain(), "weekly", "fresh")
    frame = tape.create(db, tape.Request(anchor=anchor.id, contract="NIFTY-20261218-25000-CE", latency="delayed"))
    return db, service.Request(tape=frame.id, minute=minute, gap=gap)


def test_causal_rolling_origin_and_independent_distribution():
    rows = series(60)
    predictions = f.issue(rows[:30], "1"*64)
    assert [p.horizon for p in predictions] == [5, 15, 30, 60]
    r = np.diff(np.log([c.spot for c in rows[9:30]]))
    weights = np.array([.94**15 / 5]*5 + [.06 * .94**i for i in reversed(range(15))])
    for p in predictions:
        assert p.issued == rows[29].end and p.due == p.issued + p.horizon*f.MINUTE
        assert p.available == 21 and p.reason is None
        for m in p.estimates:
            variance = p.horizon * (np.mean(r*r) if m.model == "rolling" else weights @ (r*r))
            mu = p.horizon*r.mean() if m.model == "drift" else -variance/2
            dist = norm(loc=mu, scale=variance**.5)
            assert m.variance == pytest.approx(variance, rel=1e-10)
            assert m.mean_log == pytest.approx(mu, abs=1e-13)
            assert m.mean_price == pytest.approx(rows[29].spot*np.exp(mu+variance/2), abs=1e-9)
            assert m.mean_return == pytest.approx(np.exp(mu+variance/2)-1, abs=1e-12)
            assert m.mean_abs_log == pytest.approx(dist.expect(abs, lb=mu-10*m.sigma, ub=mu+10*m.sigma,
                                                              points=[0.] if abs(mu)<10*m.sigma else None), abs=1e-9)
            assert m.quantiles == pytest.approx(rows[29].spot*np.exp(dist.ppf([.05,.5,.95])), abs=1e-9)
            down, middle = dist.cdf(np.log([.9995,1.0005]))
            assert m.probabilities == pytest.approx([down, middle-down, 1-middle], abs=1e-10)
            assert sum(m.probabilities) == pytest.approx(1., abs=1e-14)
    assert all(p.reason=="warmup" and not p.estimates for p in f.issue(rows[:20], "1"*64))
    assert f.issue(rows[:21],"1"*64)[0].estimates
    assert predictions[0].id != f.issue(rows[:30],"2"*64)[0].id
    assert len({p.id for p in predictions}) == 4


def test_no_rewriting_when_future_prices_change(tmp_path):
    db, req = fixture(tmp_path, 60)
    frame = tape.project(db, req.tape, 60)
    bars = frame.minutes
    perturbed = bars[:30] + tuple(row.model_copy(update={
        "spot":row.spot.model_copy(update={"last":row.spot.last*1.001})}) for row in bars[30:])
    a, b = [service.freeze(req, frame.request, "weekly", "fresh", x) for x in (bars, perturbed)]
    assert a.predictions[:120] == b.predictions[:120]
    assert a.predictions[120:] != b.predictions[120:]
    assert f.outcomes(a.predictions[:120], a.closes[:30]) == f.outcomes(b.predictions[:120], b.closes[:30])
    assert f.outcomes(a.predictions[:120], a.closes) != f.outcomes(b.predictions[:120], b.closes)
    # Delayed option marks never become forecasts of index volume or alter the spot input.
    clean = tape.create(db, frame.request.model_copy(update={"latency":"regular"}))
    other = service.build(db, req.model_copy(update={"tape":clean.id, "minute":30}))
    assert other.predictions == a.predictions[:120]


def test_maturity_and_matched_outcomes_only():
    rows = series(81)
    p = f.issue(rows[:21], "a"*64)
    assert not f.outcomes(p, rows[:25])[0]
    scores, summary = f.outcomes(p, rows[:26])
    assert len(scores)==1 and scores[0].forecast==p[0].id and scores[0].due==rows[25].end
    assert summary[0].scored==1 and summary[0].pending==0
    assert summary[3].pending==1 and summary[3].qlike is None
    rv = np.sum(np.diff(np.log([c.spot for c in rows[20:26]]))**2)
    assert scores[0].realized_variance == pytest.approx(rv, rel=1e-10)
    for m, loss in zip(p[0].estimates, scores[0].losses):
        assert loss.qlike == pytest.approx(np.log(m.variance)+rv/m.variance)
        target = np.array([int(k==scores[0].direction) for k in ("down","flat","up")])
        assert loss.brier == pytest.approx(np.sum((np.array(m.probabilities)-target)**2))
    missing = rows[23].model_copy(update={"spot":None,"event":None,"received":None})
    matches, summary = f.outcomes(p, rows[:23]+(missing,)+rows[24:])
    assert not matches and all(s.unmatched==1 and s.scored==0 and s.brier is None for s in summary)
    assert [x.horizon for x in f.outcomes(p, rows)[0]] == [5,15,30,60]
    with pytest.raises(ValueError, match="clock"):
        f.outcomes((p[0].model_copy(update={"due":rows[26].end}),), rows)


def test_domain_clocks_and_exact_band():
    for price, expected in [(99.949999,"down"),(99.95,"flat"),(100.05,"flat"),(100.050001,"up")]:
        assert f.classify(100., price) == expected
    rows = series(21)
    for field, value in [("received",rows[-1].end+timedelta(microseconds=1)),("event",rows[-1].end),
                         ("end",rows[-1].end+f.MINUTE),("received",rows[-1].event-timedelta(seconds=1))]:
        with pytest.raises(ValueError):
            f.issue(rows[:-1]+(rows[-1].model_copy(update={field:value}),), "0"*64)
    flat = tuple(c.model_copy(update={"spot":100.}) for c in rows)
    assert f.issue(flat, "a"*64)[0].reason=="zero_variance"
    bad = rows[:-1]+(rows[-1].model_copy(update={"spot":200.}),)
    assert f.issue(bad,"a"*64)[0].reason=="outside_domain"


def test_interruption_gaps_and_maturity_receipts(tmp_path):
    db, req = fixture(tmp_path, 60, True)
    frozen = service.create(db, req)
    data = service.replay(service.export(db, frozen.id))
    assert data.review is None and data.book.closes[16].spot is None
    assert all(x.reason=="missing_close" for x in data.book.predictions[16*4:37*4])
    assert data.book.predictions[37*4].reason is None
    after = service.review(Store(tmp_path), frozen.id, service.Reveal(advance=60))
    assert all(m.scored==23 for m in after.review.summary)
    assert len(after.review.subsequent)==60
    assert after.review.through==frozen.as_of+60*f.MINUTE
    assert service.read(db, frozen.id)==frozen
    assert service.read(db, after.id)==after
    assert service.replay(service.export(db, after.id)).review==after.review
    with pytest.raises(ValueError):
        service.review(db, after.id, service.Reveal(advance=5))


def test_no_score_without_verified_persistence(tmp_path, monkeypatch):
    db, req = fixture(tmp_path)
    with ThreadPoolExecutor(3) as pool:
        books = list(pool.map(lambda _: service.create(db, req), range(3)))
    assert books[0]==books[1]==books[2]
    with db.db() as con:
        assert con.execute("SELECT count(*) FROM artifacts WHERE kind=?", (service.BOOK,)).fetchone()[0]==1
        assert con.execute("SELECT count(*) FROM artifacts WHERE kind=?", (service.REVIEW,)).fetchone()[0]==0
    record = db.get(books[0].id, service.BOOK)
    record["predictions"][-1]["estimates"][0]["sigma"] *= 2
    fake = db.put(service.BOOK,record)
    with pytest.raises(ValueError, match="reconstruction"):
        service.review(db, fake, service.Reveal(advance=30))
    monkeypatch.setattr(service, "INSTALLED", "a"*64)
    with pytest.raises(ValueError):
        service.read(db, books[0].id)


def test_guarded_transport_canonical_replay_and_tamper(tmp_path,monkeypatch):
    db, req = fixture(tmp_path)
    monkeypatch.setattr(flagship_api,"_store",db)
    monkeypatch.setenv("Q_ENGINE_TOKEN","private-forecast-token")
    api = TestClient(flagship_api.app)
    url = "/api/research/monument/forecasts"
    body = req.model_dump()
    assert api.post(url,json=body).status_code==403
    api.headers["x-q-engine-token"]="private-forecast-token"
    for invalid in (dict(minute=True),dict(minute=0),dict(minute=61),dict(price=100),dict(order=True)):
        assert api.post(url,json={**body, **invalid}).status_code==422
    assert api.post(url,json={**body, "tape":"0"*64}).status_code==404
    frozen = api.post(url,json=body).json()
    assert frozen["review"] is None and frozen["signal"]=="NO SIGNAL"
    link=url+"/"+frozen["id"]
    assert api.get(link).json()==frozen
    original=api.get(link+"/export").content
    assert b'private-forecast-token' not in original and b'"subsequent"' not in original
    assert api.post(link+"/reviews",json={"advance":15,"prices":[]}).status_code==422
    assert api.post(link+"/reviews",json={"advance":61}).status_code==422
    assert api.post(link+"/reviews",json={"advance":8}).status_code==409
    scored = api.post(link+"/reviews",json={"advance":15}).json()
    assert len(scored["review"]["matches"])==20
    assert all(m["due"]<=scored["review"]["through"] for m in scored["review"]["matches"])
    assert api.get(link+"/export").content==original
    record=api.get(url+"/"+scored["id"]+"/export").content
    file=tmp_path/"review.json"
    file.write_bytes(record)
    cli=[sys.executable,"-B","-m","monument.forecasts",str(file)]
    assert json.loads(subprocess.check_output(cli,timeout=30))["book"]==frozen["id"]
    altered=json.loads(record)
    altered["review"]["matches"][0]["price"]+=1.
    file.write_text(canonical(altered),encoding="utf8")
    assert subprocess.run(cli,capture_output=True,timeout=30).returncode==2
    monkeypatch.setattr(db,"put",lambda *_: (_ for _ in ()).throw(OSError("private write failure")))
    failed=api.post(link+"/reviews",json={"advance":60})
    assert failed.status_code==503 and "private write" not in failed.text
