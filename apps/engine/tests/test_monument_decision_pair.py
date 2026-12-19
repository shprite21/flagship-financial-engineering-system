"""Check that self-consistent records also belong to the supplied chart and review."""
import json
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

import flagship_api
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical
from monument import decisions as d, snapshots, tape
from monument.decision_pair import replay


@pytest.fixture
def pair(tmp_path):
    store = Store(tmp_path)
    anchor = snapshots.publish(store, SyntheticChain(), "weekly", "fresh")
    name = next(x.instrument.contract for x in anchor.chain.legs
                if x.instrument.strike == 25000 and x.instrument.side == "PE")
    frames = [tape.create(store, tape.Request(anchor=anchor.id, contract=name, latency=latency))
              for latency in ("regular", "delayed")]
    return store, *frames


@pytest.mark.parametrize("minute", [1, 17, 44])
def test_cutoff_and_window_pair(pair, minute):
    store, regular, delayed = pair
    chart = tape.export(store, delayed.id)
    frozen = d.create(store, d.Request(tape=delayed.id, minute=minute))
    issue = d.export(store, frozen.id)
    assert replay(issue, chart)["review"] is None
    outcome = d.review(store, frozen.id, d.Reveal(tape=delayed.id))
    review = d.export(store, outcome.id)
    assert replay(issue, chart, review) == dict(verified=True, tape=delayed.id, id=frozen.id,
                                                minute=minute, signal="NO SIGNAL", execution="disabled",
                                                review=outcome.id)
    if minute == 1:
        assert all(row.status == "blocked_at_issue" for row in outcome.review.outcomes)
    elif minute == 17:
        assert frozen.issue.legs[1].quote is None
        with pytest.raises(ValueError, match="prefix"):
            replay(issue, tape.export(store, regular.id))
    else:
        assert all(row.status == "matured" for row in outcome.review.outcomes)
    with pytest.raises(ValueError):
        replay(review, chart)
    with pytest.raises(ValueError):
        replay(issue, chart, issue)
    with pytest.raises(ValueError, match="Oversized"):
        replay(issue, chart, b" " * 128_001)


def test_resealed_review_and_changed_issue(pair, tmp_path):
    store, regular, _ = pair
    chart = tape.export(store, regular.id)
    frozen = d.create(store, d.Request(tape=regular.id, minute=30))
    issue = d.export(store, frozen.id)
    book = d.review(store, frozen.id, d.Reveal(tape=regular.id))
    calls, puts = book.review.receipts
    altered = d.score(frozen.issue, (calls[1:], puts))
    pkg = d.Package(id=d.key(d.REVIEW, altered), issue=frozen.issue, review=altered)
    raw = canonical(pkg.model_dump(mode="json")).encode()
    assert d.verify(raw) == pkg
    with pytest.raises(ValueError, match="windows"):
        replay(issue, chart, raw)
    other = d.create(store, d.Request(tape=regular.id, minute=31))
    with pytest.raises(ValueError, match="windows"):
        replay(d.export(store, other.id), chart, d.export(store, book.id))
    for name, value in (("issue", issue), ("chart", chart), ("book", d.export(store, book.id))):
        (tmp_path / name).write_bytes(value)
    cli = [sys.executable, "-B", "-m", "monument.decision_pair", tmp_path / "issue", tmp_path / "chart",
           "--review", tmp_path / "book"]
    assert json.loads(subprocess.check_output(cli))["review"] == book.id
    (tmp_path / "book").write_bytes(raw)
    rejected = subprocess.run(cli, capture_output=True)
    assert rejected.returncode == 2 and not rejected.stdout and b"Traceback" not in rejected.stderr


def test_local_access_only_and_registry_failure(pair, monkeypatch):
    store, frame, _ = pair
    monkeypatch.setattr(flagship_api, "_store", store)
    monkeypatch.setenv("Q_ENGINE_TOKEN", "test-private-replay")
    web = TestClient(flagship_api.app)
    route = "/api/research/monument/decisions"
    selection = dict(tape=frame.id, minute=30)
    assert web.post(route, json=selection).status_code == 403
    web.headers["x-q-engine-token"] = "test-private-replay"
    for change in (dict(minute=0), dict(minute=True), dict(minute=45), dict(order=True)):
        assert web.post(route, json=selection | change).status_code == 422
    assert web.post(route, json=selection | dict(tape="a"*64)).status_code == 404
    item = route + "/" + web.post(route, json=selection).json()["id"]
    assert b"test-private-replay" not in web.get(item + "/export").content
    monkeypatch.setattr(store, "put", lambda *_: (_ for _ in ()).throw(OSError("private-path")))
    failed = web.post(item + "/reviews", json=dict(tape=frame.id))
    assert failed.status_code == 503 and "private-path" not in failed.text
