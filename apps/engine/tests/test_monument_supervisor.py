"""Isolated worker lifecycle and safety. No provider, secret, real profile or unrelated process."""
from contextlib import contextmanager
from datetime import timedelta
import json
import subprocess
import sys
from threading import Event
import time

from fastapi.testclient import TestClient
import pytest

import flagship_api
from data.chain_partitions import audit, manifest_for, verify_file
from evidence.storage import Store, digest
from monument import supervisor
from monument.schedule import LEASE_SECONDS, Plan, Recorder, inspect, utc, verify
from monument.snapshots import KIND
from monument.supervision import ACTION, KIND as RUN, Journal, Launch, exclusive, monitor, source
from monument.supervisor import child_environment, supervise


def wait_for_pause_point(store, child):
    deadline = time.monotonic() + 25
    while child.poll() is None and time.monotonic() < deadline:
        current = inspect(store)
        if len(current.receipts) == 2:
            return current
        time.sleep(.05)
    raise AssertionError("Worker did not enter the inter-slice wait")


def test_real_crash_fence_restart_preserves_budget_and_receipts(tmp_path, monkeypatch):
    store = Store(tmp_path)
    plan = Plan(interval_ms=1700)
    calls, saved = [], []
    original = supervisor.launch

    @contextmanager
    def crash_first(db, request):
        calls.append((request.budget, time.monotonic(), inspect(db).state))
        with original(db, request) as child:
            if len(calls) == 1:
                saved.extend(wait_for_pause_point(db, child).receipts)
                with pytest.raises(ValueError, match="already active"):
                    supervise(store, plan, Event())
                child.kill()
                child.wait(timeout=5)
            yield child

    monkeypatch.setattr(supervisor, "launch", crash_first)
    result = supervise(store, plan, Event(), budget=4, restarts=1)
    assert [(n, state) for n, _, state in calls] == [(4, "idle"), (2, "expired")]
    assert calls[1][1] - calls[0][1] >= LEASE_SECONDS
    assert result.schedule.state == result.supervisor.latest.phase == "paused"
    assert len(result.schedule.receipts) == 4 and result.schedule.receipts[:2] == tuple(saved)
    assert result.schedule.interruptions == 1
    incident = result.supervisor.last_incident
    assert incident.reason == "exit" and incident.phase == "waiting" and incident.return_code != 0
    assert result.supervisor.latest.attempt == 2
    assert audit(store, KIND) == {"manifests": 4, "incomplete": [], "orphans": []}
    assert len(store.list(KIND)) == 4
    verify(store, result.schedule)


def test_parent_pipe_eof_and_no_secret_inheritance(tmp_path, monkeypatch):
    for name in ("Q_ENGINE_TOKEN", "FYERS_ACCESS_TOKEN", "PYTHONPATH", "Q_PERSONAL_DATA", "UNEXPECTED"):
        monkeypatch.setenv(name, "sensitive-test-only")
    assert "sensitive-test-only" not in str(child_environment())
    store = Store(tmp_path)
    request = Launch(plan=Plan(interval_ms=30000), owner=digest(b"test"), expected_head=None,
                     source=source(), budget=10)
    with supervisor.launch(store, request) as child:
        wait_for_pause_point(store, child)
        child.stdin.close()
        assert child.wait(timeout=5) == 0
    observed = inspect(store)
    assert observed.state == "paused" and len(observed.receipts) == 2
    assert "sensitive-test-only" not in str(store.events(observed.stream))


def test_heartbeat_timeout_has_bounded_attempts(tmp_path, monkeypatch):
    # No child claims the schedule. Exercise the real watchdog on our own inert process.
    children = []
    @contextmanager
    def stalled(store, request):
        with subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                              stdin=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
            children.append(child)
            try:
                yield child
            finally:
                child.stdin.close()
                child.wait(timeout=5)

    monkeypatch.setattr(supervisor, "launch", stalled)
    monkeypatch.setattr(supervisor, "START_TIMEOUT", .05)
    store = Store(tmp_path)
    result = supervise(store, Plan(), Event(), restarts=2)
    assert len(children) == 3 and all(c.poll() is not None for c in children)
    assert result.schedule.state == "idle"
    assert result.supervisor.latest.phase == "failed" and result.supervisor.latest.reason == "timeout"
    assert result.supervisor.latest.attempt == 3
    assert [r["body"]["phase"] for r in store.events(result.supervisor.run)] == [
        "starting", "waiting", "starting", "waiting", "starting", "failed"]


def test_cancel_no_restart_or_steal(tmp_path, monkeypatch):
    stop, store = Event(), Store(tmp_path)
    original = supervisor.launch
    @contextmanager
    def cancel(db, request):
        with original(db, request) as child:
            wait_for_pause_point(db, child)
            stop.set()
            yield child
    monkeypatch.setattr(supervisor, "launch", cancel)
    plan = Plan(interval_ms=20000)
    result = supervise(store, plan, stop)
    assert result.schedule.state == "paused"
    assert result.supervisor.latest.phase == "stopped" and result.supervisor.latest.attempt == 1
    assert len(result.schedule.receipts) == 2 and len(store.list(RUN)) == 1
    lease = Recorder(store, plan)
    lease.transition("claim")
    with pytest.raises(ValueError, match="Active"):
        supervise(store, plan, Event())
    lease.transition("pause")
    with pytest.raises(ValueError, match="mismatch"):
        supervise(store, Plan(), Event())
    assert len(store.list(RUN)) == 1


@pytest.mark.parametrize("opts", [dict(restarts=-1), dict(restarts=4), dict(budget=0), dict(budget=True)])
def test_reject_limits(tmp_path, opts):
    db = Store(tmp_path)
    with pytest.raises(ValueError):
        supervise(db, Plan(), Event(), **opts)
    assert not db.list(RUN) and inspect(db).state == "idle"


def test_unverifiable_partition_blocks_launch(tmp_path, monkeypatch):
    store = Store(tmp_path)
    plan = Plan(interval_ms=100)
    paused = Recorder(store, plan).run(Event(), budget=1)
    path = verify_file(store, manifest_for(store, paused.receipts[0].snapshot))
    path.write_bytes(b"invalid")
    monkeypatch.setattr(supervisor, "launch", lambda *_: pytest.fail("Child should not start"))
    with pytest.raises(ValueError, match="Partition"):
        supervise(store, plan, Event())
    assert inspect(store) == paused and not store.list(RUN)


def test_journal_and_api_fail_closed(tmp_path, monkeypatch):
    store = Store(tmp_path)
    monkeypatch.setattr(flagship_api, "_store", store)
    monkeypatch.setenv("Q_ENGINE_TOKEN", "test-monitor-only")
    path = "/api/research/monument/monitor"
    client = TestClient(flagship_api.app)
    assert client.get(path).status_code == 403
    client.headers["x-q-engine-token"] = "test-monitor-only"
    assert client.get(path).json()["supervisor"] is None
    assert client.post(path, json={}).status_code == 405
    with exclusive(store):
        journal = Journal(store, Plan(), 1, 5)
        journal.append("starting", 1)
        with pytest.raises(ValueError, match="transition"):
            journal.append("running", 2)
        journal.pulse()
        assert monitor(store, lambda: utc()+timedelta(seconds=9)).supervisor.expired
        with pytest.raises(ValueError, match="sequence|clock"):
            monitor(store, lambda: utc()-timedelta(days=1))
        state = journal.append("failed", 1, "invalid", 65)
    response = client.get(path)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json() == state.model_dump(mode="json")
    assert b"test-monitor-only" not in response.content and b"owner" not in response.content
    with store.db() as db:
        db.execute("UPDATE monument_watch SET head=?", ("1"*64,))
    assert client.get(path).status_code == 409


def test_cli_completion_is_verified_and_idempotent(tmp_path):
    args = [sys.executable, "-m", "monument.supervisor", "--synthetic", "--root", str(tmp_path),
            "--cycle", "weekly", "--interval-ms", "100"]
    paused = json.loads(subprocess.check_output(args + ["--budget", "2"], timeout=40))
    assert paused["supervisor"]["latest"]["phase"] == "paused"
    done = json.loads(subprocess.check_output(args, timeout=40))
    assert done["schedule"]["receipts"][:2] == paused["schedule"]["receipts"]
    assert done["schedule"]["execution"] == "disabled" and done["schedule"]["state"] == "complete"
    assert done["supervisor"]["latest"]["phase"] == "complete"
    assert json.loads(subprocess.check_output(args, timeout=40)) == done
    db = Store(tmp_path/"evidence")
    assert len(db.list(RUN)) == 2
    assert all(event["action"] == ACTION for event in db.events(done["supervisor"]["run"]))
