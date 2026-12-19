"""Private, bounded rank routes, immutable input binding and exact export recovery."""
import json
import sqlite3

from fastapi.testclient import TestClient
import pytest

import flagship_api
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, digest
from monument import candidate_rank as rank, candidate_rank_store as rank_store, snapshots, tape

ROOT = "/api/research/monument/candidate-rank"
KEY = "fixture-private-token"


def inputs(store, latency="regular", strike=25000):
    anchor = snapshots.publish(store,SyntheticChain(),"weekly","fresh")
    contract = next(x.instrument.contract for x in anchor.chain.legs
                    if x.instrument.strike==strike and x.instrument.side=="CE")
    return tape.create(store,tape.Request(anchor=anchor.id,contract=contract,latency=latency)).id


@pytest.fixture(scope="module")
def profile(tmp_path_factory):
    s = Store(tmp_path_factory.mktemp("rank-route-profile"))
    return s,inputs(s),inputs(s,"delayed")


@pytest.fixture
def client(monkeypatch, profile):
    monkeypatch.setattr(flagship_api,"_store",profile[0])
    monkeypatch.setenv("Q_ENGINE_TOKEN",KEY)
    return TestClient(flagship_api.app)


def test_bounded_requests_and_gateway_token(client, profile):
    _, tid, _ = profile
    data = dict(tape=tid,minute=30)
    assert client.post(ROOT,json=data).status_code==403
    client.headers["x-q-engine-token"] = KEY
    for bad in (dict(tape="bad"),dict(minute=45),dict(minute=True),dict(minute="30"),
                dict(provider="fyers"),dict(companion="0"*64),dict(quotes=[])):
        assert client.post(ROOT,json={**data,**bad}).status_code==422
    assert client.post(ROOT,json={**data,"tape":"0"*64}).status_code==404
    assert client.get(ROOT+"/"+("0"*64)).status_code==404
    assert client.post(ROOT+"/orders",json=data).status_code in {404,405}
    assert client.post(ROOT+"/restore",json={**data,"kind":"issue","id":"0"*64,
                       "file_sha256":"0"*64,"artifact":{}}).status_code==422


def test_issue_review_reopens_and_rejects_outcome_tape_substitution(client, profile, monkeypatch):
    store, tid, other = profile
    client.headers["x-q-engine-token"] = KEY
    data = dict(tape=tid,minute=30)
    r = client.post(ROOT,json=data)
    assert r.status_code==200,r.text
    frozen = r.json()
    book,key = frozen["book"],frozen["id"]
    assert frozen["review"] is None and len(book["candidates"])==12
    assert book["execution"]=="disabled" and book["signal"]=="NO SIGNAL"
    assert "tape" not in book and tid not in json.dumps(book)
    assert {snapshots.package(store,a).body.inputs.cycle for a in book["anchors"]}=={"weekly","monthly"}
    reviewed = client.post(f"{ROOT}/{key}/review",json={"tape":tid})
    assert reviewed.status_code==200,reviewed.text
    final = reviewed.json()
    assert final["id"]!=key and final["review"]["issue_id"]==key and final["book"]==book
    assert client.post(f"{ROOT}/{key}/review",json={"tape":other}).status_code==409
    assert client.post(f"{ROOT}/{final['id']}/review",json={"tape":tid}).status_code==404
    saved = client.get(f"{ROOT}/{key}/export")
    assert saved.headers["content-disposition"]==f'attachment; filename="monument-candidate-rank-{key}.json"'
    assert saved.headers["cache-control"]=="no-store"
    assert json.loads(saved.content)==frozen and KEY.encode() not in saved.content
    monkeypatch.setattr(flagship_api,"_store",Store(store.root))
    assert client.get(f"{ROOT}/{key}").json()==frozen
    assert client.get(f"{ROOT}/{final['id']}").json()==final


def test_identical_prefix_cannot_rebind_tape(profile):
    store, tid, delayed = profile
    original = rank_store.create(store,rank_store.Request(tape=tid,minute=12))
    # Both paths are identical at minute 12; the CE delay is introduced at minute 17.
    ev,companion = rank_store._inputs(store,delayed)
    assert rank.freeze(ev,companion,12).id==original.id
    with pytest.raises(ValueError,match="already bound"):
        rank_store.create(store,rank_store.Request(tape=delayed,minute=12))
    with pytest.raises(ValueError,match="does not match"):
        rank_store.review(store,original.id,rank_store.Reveal(tape=delayed))
    reopened = rank_store.read(store,original.id)
    assert reopened==original
    with pytest.raises(sqlite3.IntegrityError,match="immutable"):
        with store.db() as db:
            db.execute(f"UPDATE {rank_store._CONTEXT} SET tape_id=? WHERE issue_id=?",(delayed,original.id))


def test_equal_synthetic_lane_reopens_but_never_changes_original_tape(profile):
    store, tid, _ = profile
    other_strike = inputs(store,strike=25050)
    assert other_strike!=tid
    requested = rank_store.Request(tape=tid,minute=32)
    issue = rank_store.create(store,requested)
    assert rank_store.create(store,rank_store.Request(tape=other_strike,minute=32))==issue
    assert rank_store.review(store,issue.id,rank_store.Reveal(tape=other_strike))==rank_store.review(
        store,issue.id,rank_store.Reveal(tape=tid))
    assert rank_store._context(store,issue.id)==tid


def test_exact_metadata_only_restore_from_new_profile(client, profile, tmp_path, monkeypatch):
    store, tid, _ = profile
    original = rank_store.create(store,rank_store.Request(tape=tid,minute=31))
    reviewed = rank_store.review(store,original.id,rank_store.Reveal(tape=tid))
    original_bytes = rank_store.export(store,original.id)
    review_bytes = rank_store.export(store,reviewed.id)
    new_store = Store(tmp_path)
    assert inputs(new_store)==tid
    monkeypatch.setattr(flagship_api,"_store",new_store)
    client.headers["x-q-engine-token"] = KEY
    bad=dict(tape=tid,minute=31,kind="review",id=reviewed.id,file_sha256="0"*64)
    assert client.post(ROOT+"/restore",json=bad).status_code==409
    assert client.get(f"{ROOT}/{original.id}").status_code==404
    r = client.post(ROOT+"/restore",json={**bad,"file_sha256":digest(review_bytes)})
    assert r.status_code==200,r.text
    assert client.get(f"{ROOT}/{reviewed.id}/export").content==review_bytes
    assert client.get(f"{ROOT}/{original.id}/export").content==original_bytes
