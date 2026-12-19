"""Crash, restart, chronology, single ownership and read-only transport."""
from datetime import datetime, timedelta, timezone
import json
import sqlite3
import subprocess
import sys
from threading import Event

from fastapi.testclient import TestClient
import pytest

import flagship_api
from data.chain_partitions import audit, manifest_for, verify_file
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, digest
from monument import schedule
from monument.schedule import Plan, Recorder, inspect, verify
from monument.snapshots import KIND, publish


class Clock:
    def __init__(self):
        self.value = datetime(2026, 12, 20, tzinfo=timezone.utc)
        self.waits = []

    def __call__(self):
        return self.value

    def is_set(self):
        return False

    def wait(self, interval):
        self.waits.append(interval)
        self.value += timedelta(seconds=interval)
        return False


def test_both_expiries_ledger_and_idempotence(tmp_path):
    store, clock = Store(tmp_path), Clock()
    assert inspect(store).state == "idle"
    plan = Plan(interval_ms=3100)
    paused = Recorder(store, plan, clock).run(clock, budget=3)
    assert paused.state == "paused" and len(paused.receipts) == 3
    with pytest.raises(ValueError, match="frozen"):
        Recorder(store, Plan(), clock).run(clock)
    done = Recorder(Store(tmp_path), plan, clock).run(clock)
    assert done.state == "complete" and done.receipts[:3] == paused.receipts
    assert clock.waits == [1, 1, 1, .1] * 4
    assert len(done.receipts) == done.total == 10
    assert [r.cycle for r in done.receipts] == ["weekly", "monthly"] * 5
    assert [r.received for r in done.receipts] == [42]*4 + [41]*2 + [42]*4
    assert [r.usable for r in done.receipts] == [42]*2 + [41]*6 + [42]*2
    assert len({r.snapshot for r in done.receipts}) == 10
    for i, r in enumerate(done.receipts):
        assert r.cutoff == datetime(2026, 12, 14, 5, 0, (i//2)*5, tzinfo=timezone.utc)
        assert r.recorded == datetime(2026, 12, 20, tzinfo=timezone.utc) + timedelta(seconds=(i//2)*3.1)
    assert Recorder(store, plan, clock).run(clock) == done
    assert audit(store, KIND) == dict(manifests=10, incomplete=[], orphans=[])
    events = store.events(done.stream)
    assert len(events) == done.sequence == 14
    previous = done.stream
    for i, e in enumerate(events, 1):
        assert e["body"]["seq"] == i and e["body"]["previous"] == previous
        previous = digest(e["body"])
    assert previous == done.head


def test_interruption_between_publication_and_cursor_commit(tmp_path):
    db, clock, plan = Store(tmp_path), Clock(), Plan(cycles="monthly")
    dead = Recorder(db, plan, clock)
    dead.transition("claim")
    pending = publish(db, SyntheticChain(), "monthly", "fresh")
    clock.wait(11.999)
    with pytest.raises(ValueError, match="Another"):
        Recorder(Store(tmp_path), plan, clock).run(clock)
    clock.wait(.001)
    assert inspect(db, clock).state == "expired"
    next_worker = Recorder(db, plan, clock)
    assert next_worker.transition("claim").interruptions == 1
    with pytest.raises(ValueError, match="lease"):
        dead.transition("saved", snapshot=pending)
    with pytest.raises(ValueError, match="order"):
        next_worker.transition("saved", snapshot=publish(db, SyntheticChain(), "monthly", "stale"))
    assert len(inspect(db, clock).receipts) == 0
    next_worker.transition("pause")
    done = Recorder(db, plan, clock).run(clock)
    assert done.receipts[0].snapshot == pending.id and len(done.receipts) == 5
    assert len(db.list(KIND)) == 5


def test_retries_cancel_gap_and_repair(tmp_path, monkeypatch):
    db, clock, plan = Store(tmp_path), Clock(), Plan(cycles="weekly", interval_ms=200)
    def failed(*args):
        raise sqlite3.OperationalError("sensitive failure context")

    monkeypatch.setattr(schedule, "publish", failed)
    gap = Recorder(db, plan, clock).run(clock)
    assert gap.state == "gap" and not gap.receipts and gap.retries == 2
    assert len(clock.waits) == 2 and .25 <= clock.waits[0] <= .35 and .5 <= clock.waits[1] <= .6
    assert "sensitive" not in str(db.events(gap.stream))
    monkeypatch.setattr(schedule, "publish", publish)
    stop = Event()
    stop.set()
    assert Recorder(db, plan, clock).run(stop).state == "paused"
    fixed = Recorder(db, plan, clock).run(clock)
    assert fixed.state == "complete" and fixed.interruptions == 1
    assert fixed.receipts[0].recorded >= gap.heartbeat
    assert fixed.receipts[0].cutoff < gap.heartbeat


def test_cancel_during_sleep_and_verify_corruption(tmp_path, monkeypatch):
    db, plan, clock = Store(tmp_path), Plan(cycles="weekly"), Clock()
    monkeypatch.setattr(clock, "wait", lambda duration: True)
    paused = Recorder(db, plan, clock).run(clock)
    assert paused.state == "paused" and len(paused.receipts) == 1
    path = verify_file(db, manifest_for(db, paused.receipts[0].snapshot))
    path.write_bytes(b"incomplete")
    with pytest.raises(ValueError, match="Partition"):
        Recorder(db, plan, clock).run(clock)
    assert inspect(db, clock).state == "gap"
    with pytest.raises(ValueError, match="Partition"):
        verify(db, paused)


def test_source_clock_and_event_rejection(tmp_path, monkeypatch):
    db, plan, clock = Store(tmp_path), Plan(), Clock()
    worker = Recorder(db, plan, clock)
    worker.transition("claim")
    clock.wait(-1)
    with pytest.raises(ValueError, match="clock"):
        inspect(db, clock)
    clock.wait(1)
    with pytest.raises(ValueError, match="transition"):
        worker.transition("complete")
    with monkeypatch.context() as context:
        context.setattr(schedule, "WORKER", "b"*64)
        assert not inspect(db, clock).current_source
        with pytest.raises(ValueError, match="changed"):
            worker.transition("heartbeat")
    with db.db() as con:
        con.execute("UPDATE monument_lease SET head=?", ("0"*64,))
    with pytest.raises(ValueError, match="head"):
        inspect(db, clock)


@pytest.mark.parametrize("kwargs", [dict(interval_ms=0), dict(interval_ms=True), dict(interval_ms=60001),
                                    dict(cycles="fyers"), dict(provider="fyers"), dict(live=True)])
def test_invalid_plans(kwargs):
    with pytest.raises(ValueError):
        Plan(**kwargs)


def test_cli_to_read_only_api(tmp_path, monkeypatch):
    db = Store(tmp_path / "evidence")
    monkeypatch.setattr(flagship_api, "_store", db)
    monkeypatch.setenv("Q_ENGINE_TOKEN", "fixture")
    client = TestClient(flagship_api.app)
    path = "/api/research/monument/schedule"
    assert client.get(path).status_code == 403
    client.headers["x-q-engine-token"] = "fixture"
    assert client.get(path).json()["state"] == "idle"
    assert client.post(path, json={}).status_code == 405
    cli = [sys.executable, "-m", "monument.worker", "--root", str(tmp_path)]
    capture = cli + ["--synthetic", "--interval-ms", "100"]
    initial = json.loads(subprocess.check_output(capture + ["--budget", "1"]))
    assert initial["state"] == "paused" and len(initial["receipts"]) == 1
    assert client.get(path).json() == initial
    final = json.loads(subprocess.check_output(capture))
    assert final == json.loads(subprocess.check_output(cli + ["--verify"]))
    response = client.get(path)
    assert response.json() == final and response.headers["cache-control"] == "no-store"
    assert final["state"] == "complete" and final["execution"] == "disabled"
    assert b"fixture" not in response.content and b"owner" not in response.content
    with db.db() as con:
        con.execute("DELETE FROM monument_lease")
    assert client.get(path).status_code == 409

def test_abrupt_child_exit_before_journal_then_real_lease_expiry(tmp_path):
    """Crash only the isolated test child after the first partition is durable."""
    import time
    child = """
import os, sys
from threading import Event
from monument import schedule
from evidence.storage import Store
original = schedule.publish
def interrupt(*args):
    original(*args)
    os._exit(77)
schedule.publish = interrupt
schedule.Recorder(Store(sys.argv[1]), schedule.Plan(interval_ms=100)).run(Event())
"""
    result = subprocess.run([sys.executable, "-c", child, str(tmp_path)], timeout=45)
    assert result.returncode == 77
    store = Store(tmp_path)
    status = inspect(store)
    assert status.state == "running" and not status.receipts
    prior, = store.list(KIND)
    plan = Plan(interval_ms=100)
    with pytest.raises(ValueError, match="Another"):
        Recorder(store, plan).run(Event())
    deadline = time.monotonic() + schedule.LEASE_SECONDS + 5
    while inspect(store).state == "running" and time.monotonic() < deadline:
        time.sleep(.25)
    assert inspect(store).state == "expired"
    completed = Recorder(store, plan).run(Event())
    assert completed.state == "complete" and completed.interruptions == 1
    assert completed.receipts[0].snapshot == prior["id"]
    assert len(store.list(KIND)) == len(completed.receipts) == 10
    assert audit(store, KIND) == dict(manifests=10, orphans=[], incomplete=[])
    verify(store, completed)
