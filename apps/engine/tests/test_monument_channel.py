"""Capture status transport is read-only. Use real local journal and ASGI clients."""
import json
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import flagship_api
from evidence.storage import Store, digest
from monument import channel
from monument.api import routes
from monument.schedule import Plan, Recorder

BASE = "/api/research/monument/monitor"
SUB = BASE + "/subscription"
WS = BASE + "/stream"
ORIGIN = "http://127.0.0.1:5273"
HEADERS = {"x-q-engine-token": "test-only", "origin": ORIGIN}


@pytest.fixture
def client_store(tmp_path, monkeypatch):
    store = Store(tmp_path)
    monkeypatch.setenv("Q_ENGINE_TOKEN", "test-only")
    monkeypatch.setattr(flagship_api, "_store", store)
    monkeypatch.setattr(channel, "PERIOD", .025)
    return TestClient(flagship_api.app), store


def subscribe(client, cursor=None):
    r = client.post(SUB, json={"cursor": cursor}, headers=HEADERS)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    return r.json()


def connect(client, ticket, headers=HEADERS, suffix=""):
    return client.websocket_connect(WS+suffix, headers=dict(headers), subprotocols=[
        channel.PROTOCOL, "grant." + ticket["grant"]])


def test_subscription_contract_and_token_boundary(client_store):
    client, store = client_store
    app = FastAPI()
    app.include_router(routes(lambda: store))
    schema = app.openapi()
    assert SUB in schema["paths"] and "Subscription" in schema["components"]["schemas"]
    for headers in ({}, {**HEADERS, "origin": "https://example.invalid"}, {"origin": ORIGIN}):
        assert client.post(SUB, json={"cursor": None}, headers=headers).status_code == 403
    for bad in ({"cursor": {}, "activate": True}, {}, {"cursor": {"sequence": -1}}):
        assert client.post(SUB, json=bad, headers=HEADERS).status_code == 422
    assert not store.list(channel.KIND)
    ticket = subscribe(client)
    for headers, suffix in [({"origin": ORIGIN}, ""), (HEADERS, "?extra=true"),
                            ({**HEADERS, "origin": "http://localhost:5273"}, ""), (HEADERS, "")]:
        with pytest.raises(WebSocketDisconnect), connect(client, ticket, headers, suffix):
            pytest.fail("unexpected upgrade")


def test_reconnect_replays_missing_steps_without_duplicate_effects(client_store):
    client, store = client_store
    ticket = subscribe(client)
    cursor = ticket["frame"]["cursor"]
    assert cursor["sequence"] == 0 and ticket["frame"]["kind"] == "snapshot"
    writer = Recorder(store, Plan(interval_ms=100))
    first = writer.run(Event(), 1)
    with connect(client, ticket) as ws:
        assert ws.accepted_subprotocol == channel.PROTOCOL
        frame = ws.receive_json()
        assert frame["kind"] == "delta"
        assert [t["step"]["action"] for t in frame["changes"]] == ["start", "saved", "pause"]
        assert [t["step"]["seq"] for t in frame["changes"]] == [1, 2, 3]
        assert frame["cursor"]["head"] == first.head
        for change in frame["changes"]:
            assert change["event_id"] == digest(change["step"])
        ws.send_json({k: frame[k] for k in ("cursor", "observed_at")})
        same = ws.receive_json()
        assert same["cursor"] == frame["cursor"] and same["changes"] == [] and same["kind"] == "heartbeat"
        ws.send_json({"cursor": cursor, "observed_at": same["observed_at"]})
        assert ws.receive()["code"] == 1008
    with pytest.raises(WebSocketDisconnect), connect(client, ticket):
        pytest.fail("reused grant")
    later = Recorder(store, writer.plan).run(Event(), 1)
    replay = subscribe(client, frame["cursor"])["frame"]
    assert replay["cursor"]["head"] == later.head
    assert [t["step"]["seq"] for t in replay["changes"]] == [4, 5, 6]
    assert replay["changes"][0]["step"]["previous"] == frame["cursor"]["head"]
    assert len(replay["status"]["schedule"]["receipts"]) == 2
    key = cursor["channel"]
    assert channel.profile(Store(store.root)) == key
    events = store.events(key)
    assert [e["body"]["event"] for e in events] == ["connected", "wrong_ack"]
    assert events[1]["body"]["previous"] == digest(events[0]["body"])
    assert ticket["grant"] not in json.dumps(events) and "test-only" not in json.dumps(events)


@pytest.mark.parametrize("field", ["channel", "head", "sequence", "source"])
def test_invalid_prefix_even_with_identical_plan(client_store, field):
    client, store = client_store
    writer = Recorder(store, Plan())
    writer.transition("claim")
    cursor = subscribe(client)["frame"]["cursor"]
    writer.transition("pause")
    cursor[field] = 999 if field == "sequence" else "c"*64
    r = client.post(SUB, json={"cursor": cursor}, headers=HEADERS)
    assert r.status_code == 409 and "grant" not in r.json()


def test_bounded_refresh_requires_matching_history(tmp_path):
    store = Store(tmp_path)
    key = channel.profile(store)
    writer = Recorder(store, Plan())
    writer.transition("claim")
    old = channel.project(store, key)
    for _ in range(33):
        writer.transition("pause")
        writer.transition("claim")
    frame = channel.project(store, key, old.cursor)
    assert frame.kind == "refresh" and frame.cursor.sequence == 67 and not frame.changes
    with pytest.raises(channel.Mismatch):
        channel.project(store, key, old.cursor.model_copy(update={"head": "4"*64}))
    other = Store(tmp_path / "second")
    with pytest.raises(channel.Mismatch):
        channel.project(other, channel.profile(other), old.cursor)


def test_ticket_expiry_limits_and_scope(monkeypatch):
    access = channel.Access()
    fake = SimpleNamespace(monotonic=lambda: 1.)
    monkeypatch.setattr(channel, "time", fake)
    tokens = [access.issue(ORIGIN, None) for _ in range(channel.MAX_PENDING)]
    with pytest.raises(HTTPException) as exc:
        access.issue(ORIGIN, None)
    assert exc.value.status_code == 429
    fake.monotonic = lambda: 1. + channel.LIFETIME
    assert access.take(tokens[0], ORIGIN) is None
    valid = access.issue(ORIGIN, None)
    assert len(access.pending) == 1
    assert access.take(valid, ORIGIN) and not access.take(valid, ORIGIN)
    access.active = channel.MAX_ACTIVE
    with pytest.raises(HTTPException):
        access.issue(ORIGIN, None)


def test_slow_reader_and_invalid_confirmation(client_store, monkeypatch):
    client, _ = client_store
    monkeypatch.setattr(channel, "ACK_TIMEOUT", .15)
    for message, code in [(None, 1013), ("bad", 1008), ("x"*1025, 1008)]:
        with connect(client, subscribe(client)) as ws:
            ws.receive_json()
            if message:
                ws.send_text(message)
            assert ws.receive()["code"] == code


def test_source_or_journal_change_invalidates_open_stream(client_store, monkeypatch):
    client, store = client_store
    writer = Recorder(store, Plan())
    writer.transition("claim")
    with connect(client, subscribe(client)) as ws:
        first = ws.receive_json()
        monkeypatch.setattr(channel, "version", lambda: "0"*64)
        ws.send_json({k: first[k] for k in ("cursor","observed_at")})
        assert ws.receive()["code"] == 4009
    monkeypatch.setattr(channel, "version", lambda: channel.INSTALLED)
    with store.db() as db:
        db.execute("UPDATE monument_lease SET head=?", ("0"*64,))
    assert client.post(SUB, json={"cursor":None}, headers=HEADERS).status_code == 409


def test_export_pins_capture_head_and_checks_replayed_state(client_store):
    from evidence.storage import canonical
    from monument import capture_log

    client, store = client_store
    writer = Recorder(store, Plan(interval_ms=100))
    status = writer.run(Event(), 1)
    url = BASE + "/export/" + status.head
    assert client.get(url).status_code == 403
    assert client.get(url, headers=HEADERS).status_code == 404
    assert not store.list(channel.KIND)
    ticket = subscribe(client)
    key = ticket["frame"]["cursor"]["channel"]
    channel.trace(store, key, "1"*32, "connected", 2)
    channel.trace(store, key, "1"*32, "timeout", 3)
    channel.trace(store, key, "2"*32, "connected", 3)
    channel.trace(store, key, "3"*32, "rejected_cursor", None)
    resp = client.get(url, headers=HEADERS)
    assert resp.status_code == 200 and resp.headers["cache-control"] == "no-store"
    assert status.head in resp.headers["content-disposition"]
    assert not any(s in resp.text for s in [ticket["grant"], "test-only", store.get(key)["nonce"], str(store.root)])
    result = capture_log.replay(resp.content)
    assert result["sessions_without_close"] == 1 and result["session_events"] == 4
    assert result["receipts"] == 1 and result["sequence"] == 3 and result["head"] == status.head
    assert result["execution"] == "disabled"
    with pytest.raises(ValueError):
        capture_log.replay(resp.content + b" ")
    for field in ("order", "session", "previous", "cursor", "source", "change", "state", "receipt", "truncated"):
        data = resp.json()
        body = data["body"]
        if field == "order":
            body["changes"].reverse()
        if field == "session":
            body["sessions"][1]["session"] = "9"*32
        if field == "previous":
            body["sessions"][1]["previous"] = "9"*64
        if field == "cursor":
            body["cursor"]["sequence"] += 1
        if field == "source":
            body["verifier"] = "9"*64
        if field == "change":
            body["changes"][1]["step"]["owner"] = "9"*64
        if field == "state":
            body["schedule"]["state"] = "running"
        if field == "receipt":
            body["schedule"]["receipts"][0]["usable"] -= 1
        if field == "truncated":
            body["sessions"].pop()
        data["id"] = digest(body)
        with pytest.raises(ValueError):
            capture_log.replay(canonical(data).encode())
    writer.transition("claim")
    assert client.get(url, headers=HEADERS).status_code == 409
    assert capture_log.replay(resp.content) == result


def test_checkpoint_and_export_limits(client_store, monkeypatch):
    from monument import capture_log

    client, store = client_store
    writer = Recorder(store, Plan())
    status = writer.transition("claim")
    url = BASE + "/export/" + status.head
    key = subscribe(client)["frame"]["cursor"]["channel"]
    channel.trace(store, key, "1"*32, "connected", 1)
    with monkeypatch.context() as m:
        m.setattr(capture_log, "MAX_EVENTS", 0)
        assert client.get(url, headers=HEADERS).status_code == 413
    with monkeypatch.context() as m:
        m.setattr(capture_log, "MAX_BYTES", 100)
        assert client.get(url, headers=HEADERS).status_code == 413
    with store.db() as db:
        db.execute("UPDATE monument_channel_head SET head=?", ("0"*64,))
    assert client.get(url, headers=HEADERS).status_code == 409
    assert client.post(SUB, json={"cursor":None}, headers=HEADERS).status_code == 409
    with pytest.raises(channel.Mismatch):
        channel.project(store, key)
