"""Independent readback and fault injection for the synthetic index chain partitions."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import duckdb
import pytest
from fastapi.testclient import TestClient

import flagship_api
from data.chain_partitions import (BRONZE, MANIFEST, audit, contract_history, folder,
                                   manifest_for, verify_file)
from data.synthetic_chain import STEPS, SyntheticChain
from evidence.storage import Store, digest
from monument.capture import backfill
from monument.snapshots import KIND, package, publish, read, replay


def history(store, snap):
    return contract_history(store, KIND, snap.id, snap.chain,
                            snap.chain.legs[20].instrument.contract)


def test_history_coverage_and_no_lookahead(tmp_path):
    db = Store(tmp_path)
    snapshots = [publish(db, SyntheticChain(), "weekly", step) for step in STEPS]
    original = snapshots[0]
    reference = history(db, original)
    assert len(reference) == 1 and reference[0].snapshot == original.id
    assert reference[0].event < reference[0].received <= reference[0].cutoff
    assert reference[0].bid == original.chain.legs[20].quote.bid
    points = history(Store(tmp_path), snapshots[-1])
    assert [p.snapshot for p in points] == [s.id for s in reversed(snapshots)]
    assert [p.reasons for p in points] == [(), ("crossed_book",), ("missing_quote",),
                                           ("stale_quote",), ()]
    assert points[2].last is None and points[2].event is None
    assert points[1].ask < points[1].bid
    assert history(db, original) == reference
    other = publish(db, SyntheticChain(), "monthly", "fresh")
    assert len(history(db, other)) == 1
    assert history(db, snapshots[-1]) == points
    assert audit(db, KIND) == {"manifests": 6, "orphans": [], "incomplete": []}
    for snap in snapshots:
        manifest = manifest_for(db, snap.id)
        raw = db.get(manifest["bronze"], BRONZE)
        assert digest(raw) == snap.chain.input_sha256
        path = verify_file(db, manifest)
        assert path.read_bytes()[:4] == path.read_bytes()[-4:] == b"PAR1"
        with duckdb.connect(config={"threads": "1"}) as conn:
            observed = conn.execute(
                "SELECT contract,bid,ask,volume,oi FROM read_parquet(?) ORDER BY strike,side",
                [str(path)]).fetchall()
        by_symbol = {q["symbol"]: q for q in raw["quotes"]}
        expected = [(c["contract"], *(by_symbol.get(c["symbol"], {}).get(key)
                    for key in ("bid", "ask", "volume", "oi"))) for c in raw["contracts"]]
        assert observed == expected


def test_subsecond_cutoff_strictness(tmp_path):
    db = Store(tmp_path)
    original = publish(db, SyntheticChain(), "weekly", "fresh")

    class Later(SyntheticChain):
        def snapshot(self, cycle, scenario):
            point = super().snapshot(cycle, scenario)
            return point.model_copy(update={"cutoff": point.cutoff + timedelta(microseconds=1)})

    new = publish(db, Later(), "weekly", "fresh")
    assert [p.snapshot for p in history(db, original)] == [original.id]
    assert [p.snapshot for p in history(db, new)] == [new.id, original.id]


@pytest.mark.parametrize("interrupted", [MANIFEST, KIND])
def test_failed_publish_retries_do_not_overwrite(interrupted, tmp_path, monkeypatch):
    db = Store(tmp_path)
    source = SyntheticChain()
    early = publish(db, source, "weekly", "fresh")
    before = history(db, early)
    put = db.put

    def fail(kind, body):
        if kind == interrupted:
            raise sqlite3.OperationalError("test interruption")
        return put(kind, body)

    monkeypatch.setattr(db, "put", fail)
    with pytest.raises(sqlite3.OperationalError):
        publish(db, source, "weekly", "recovered")
    status = audit(db, KIND)
    assert len(status["incomplete" if interrupted == KIND else "orphans"]) == 1
    assert len(db.list(KIND)) == 1
    assert history(db, early) == before
    files = {p: p.stat().st_mtime_ns for p in folder(db).rglob("*.parquet")}
    restarted = Store(tmp_path)
    fixed = publish(restarted, source, "weekly", "recovered")
    assert len(history(restarted, fixed)) == 2
    assert audit(restarted, KIND) == {"manifests": 2, "orphans": [], "incomplete": []}
    assert all(p.stat().st_mtime_ns == timestamp for p, timestamp in files.items())


def test_repeat_and_corruption(tmp_path):
    store = Store(tmp_path)
    def publish_one(_):
        return publish(store, SyntheticChain(), "monthly", "fresh")
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(publish_one, range(2))
    assert a == b and len(store.list(KIND)) == len(store.list(MANIFEST)) == 1
    path = verify_file(store, manifest_for(store, a.id))
    path.write_bytes(b"damaged")
    for check in (lambda: history(store, a), lambda: audit(store, KIND), lambda: publish_one(0)):
        with pytest.raises(ValueError, match="changed"):
            check()
    assert path.read_bytes() == b"damaged"
    assert read(store, a.id) == a  # Full original evidence remains independent of this index.


def test_cli_and_history_api(tmp_path, monkeypatch):
    db, output = Store(tmp_path / "store"), tmp_path / "exports"
    cases = ("weekly", "monthly")
    first = list(backfill(db, cases, ["fresh"], output))
    assert first == list(backfill(db, cases, ["fresh"], output))
    assert len(list(output.glob("*.json"))) == 2
    key = first[0]["id"]
    path = output / f"{key}.json"
    assert replay(path.read_bytes()).id == key
    path.write_text("altered")
    with pytest.raises(ValueError, match="differs"):
        list(backfill(db, cases, ["fresh"], output))
    monkeypatch.setattr(flagship_api, "_store", db)
    monkeypatch.setenv("Q_ENGINE_TOKEN", "fixture")
    client = TestClient(flagship_api.app)
    url = f"/api/research/monument/snapshots/{key}/history/"
    contract = package(db, key).body.inputs.contracts[20].contract
    assert client.get(url + contract).status_code == 403
    client.headers["x-q-engine-token"] = "fixture"
    assert client.get(url + "unknown").status_code == 422
    assert client.get(url + "OTHER").status_code == 404
    resp = client.get(url + contract)
    assert resp.status_code == 200 and resp.json()[0]["snapshot"] == key
    verify_file(db, manifest_for(db, key)).write_bytes(b"tamper")
    assert client.get(url + contract).status_code == 409
