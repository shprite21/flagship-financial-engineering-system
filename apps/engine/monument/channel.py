"""Authenticated, read-only projection of a profile's verified capture journal."""
import asyncio
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import Field, model_validator

from data.index_chain import Count, Digest, Instant, Record
from evidence.storage import Store, canonical, digest
from monument.schedule import ACTION, Step, utc, view
from monument.supervision import Monitor, health

KIND = "monument_capture_channel_v1"
TRACE = "monument_channel_session_v1"
PROTOCOL = "monument.watch.v1"
SCOPE = "research.monument.capture"
ORIGIN = re.compile(r"http://(?:127\.0\.0\.1|localhost):[1-9][0-9]{0,4}")
LIFETIME = 15
MAX_DELTA = 64
MAX_PENDING = 32
MAX_ACTIVE = 8
ACK_TIMEOUT = 7
PERIOD = .75


class Cursor(Record):
    channel: Digest
    source: Digest
    sequence: Count
    head: Digest | None

    @model_validator(mode="after")
    def matches(self):
        if bool(self.sequence) != bool(self.head):
            raise ValueError("Missing or unexpected head")
        return self


class Resume(Record):
    cursor: Cursor | None


class Transition(Record):
    event_id: Digest
    step: Step


class SessionEvent(Record):
    channel: Digest
    session: str = Field(pattern="^[a-f0-9]{32}$")
    event: Literal["connected", "disconnect", "timeout", "invalid_ack", "wrong_ack",
                   "invalid_journal", "storage", "rejected_cursor"]
    cursor: Count | None
    sequence: Count
    previous: Digest
    at: Instant


class Frame(Record):
    schema_version: Literal[1] = 1
    scope: Literal["research.monument.capture"] = SCOPE
    kind: Literal["snapshot", "delta", "heartbeat", "refresh"]
    observed_at: Instant
    cursor: Cursor
    changes: tuple[Transition, ...] = Field(max_length=MAX_DELTA)
    status: Monitor


class Subscription(Record):
    frame: Frame
    grant: Digest
    ttl_seconds: Literal[15] = LIFETIME


class Confirmation(Record):
    cursor: Cursor
    observed_at: Instant


def version():
    return digest(Path(__file__).read_bytes())


INSTALLED = version()


class Mismatch(ValueError):
    pass


def _profile(db):
    rows = db.execute("SELECT id,body FROM artifacts WHERE kind=? LIMIT 2", (KIND,)).fetchall()
    if not rows:
        return None
    key, raw = rows[0]
    if len(rows) != 1 or digest({"kind": KIND, "body": json.loads(raw)}) != key:
        raise Mismatch("Channel identity changed")
    return key


def trace_head(db, key):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='monument_channel_head'").fetchone():
        raise Mismatch("Missing session checkpoint")
    checkpoint = db.execute("SELECT head FROM monument_channel_head WHERE channel=?", (key,)).fetchone()
    last = db.execute("SELECT body FROM events WHERE artifact=? AND action=? ORDER BY seq DESC LIMIT 1",
                      (key, TRACE)).fetchone()
    entry = SessionEvent.model_validate_json(last[0]) if last else None
    head = digest(entry.model_dump(mode="json")) if entry else key
    if not checkpoint or checkpoint[0] != head or (entry and entry.channel != key):
        raise Mismatch("Invalid session checkpoint")
    return head, entry


def profile(store):
    """A plan can be identical in two stores. A cursor must identify this store too."""
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = _profile(db)
        if existing:
            trace_head(db, existing)
            return existing
        if db.execute("SELECT 1 FROM events WHERE action=? LIMIT 1", (TRACE,)).fetchone():
            raise Mismatch("Missing channel")
        value = dict(scope=SCOPE, nonce=secrets.token_hex(32))
        key = digest(dict(kind=KIND, body=value))
        db.execute("INSERT INTO artifacts VALUES(?,?,?,?)", (key, KIND, canonical(value), utc().isoformat()))
        db.execute("CREATE TABLE IF NOT EXISTS monument_channel_head(channel TEXT PRIMARY KEY, head TEXT NOT NULL)")
        db.execute("INSERT INTO monument_channel_head VALUES(?,?)", (key, key))
        return key


def trace(store, key, session, event, sequence):
    """Link transport events separately from economic events. No grant, address or token."""
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE")
        previous, prev = trace_head(db, key)
        at = utc()
        if prev and at < prev.at:
            raise ValueError("Invalid trace clock")
        entry = SessionEvent(channel=key, session=session, event=event, cursor=sequence,
                             sequence=prev.sequence + 1 if prev else 1, previous=previous,
                             at=at).model_dump(mode="json")
        db.execute("INSERT INTO events(artifact,action,body,created) VALUES(?,?,?,?)",
                   (key, TRACE, canonical(entry), entry["at"]))
        db.execute("UPDATE monument_channel_head SET head=? WHERE channel=?", (digest(entry), key))


def project(store, key, since=None, clock=utc):
    """One SQLite read snapshot for the hash chain, worker, supervisor and replay suffix."""
    with store.db() as db:
        db.execute("BEGIN")
        if _profile(db) != key or version() != INSTALLED:
            raise Mismatch("Channel version changed")
        _, last = trace_head(db, key)
        now = clock()
        if last and now < last.at:
            raise Mismatch("Invalid session clock")
        schedule = view(db, now)
        status = Monitor(schedule=schedule, supervisor=health(db, now))
        cursor = Cursor(channel=key, source=INSTALLED, sequence=schedule.sequence, head=schedule.head)
        kind, changes = "snapshot", ()
        if since is not None:
            if since.channel != key or since.source != INSTALLED or since.sequence > cursor.sequence:
                raise Mismatch("Unknown cursor")
            if since.sequence == cursor.sequence:
                if since != cursor:
                    raise Mismatch("Divergent head")
                kind = "heartbeat"
            else:
                # view already authenticated every preceding step and its final committed head.
                start = max(0, since.sequence - 1)
                rows = db.execute("SELECT body FROM events WHERE artifact=? AND action=? ORDER BY seq LIMIT ? OFFSET ?",
                                  (schedule.stream, ACTION, MAX_DELTA + 1, start))
                if since.sequence and digest(json.loads(next(rows)[0])) != since.head:
                    raise Mismatch("Divergent prefix")
                if cursor.sequence - since.sequence > MAX_DELTA:
                    kind = "refresh"
                else:
                    kind = "delta"
                    changes = tuple(Transition(event_id=digest(json.loads(raw)), step=Step.model_validate_json(raw))
                                    for raw, in rows)
                    if len(changes) != cursor.sequence - since.sequence or changes[-1].event_id != cursor.head:
                        raise Mismatch("Incomplete suffix")
        return Frame(kind=kind, observed_at=now, cursor=cursor, status=status, changes=changes)


@dataclass(frozen=True)
class Permit:
    origin: str
    deadline: float
    cursor: Cursor
    session: str


class Access:
    """Only accessed from the engine event loop. Never issue a reusable session credential."""
    def __init__(self):
        self.pending = {}
        self.active = 0

    def issue(self, origin, cursor):
        now = time.monotonic()
        self.pending = {k: p for k, p in self.pending.items() if p.deadline > now}
        if len(self.pending) >= MAX_PENDING or self.active >= MAX_ACTIVE:
            raise HTTPException(429, "Capture connection limit reached.")
        token = secrets.token_hex(32)
        self.pending[digest(token)] = Permit(origin, now + LIFETIME, cursor, secrets.token_hex(16))
        return token

    def take(self, token, origin):
        p = self.pending.pop(digest(token), None)
        if p and p.origin == origin and p.deadline > time.monotonic() and self.active < MAX_ACTIVE:
            return p
        return None


async def deliver(socket, store, permit):
    cursor = permit.cursor
    key = cursor.channel
    event, code = "disconnect", 1000
    try:
        await asyncio.to_thread(trace, store, key, permit.session, "connected", cursor.sequence)
        await socket.accept(subprotocol=PROTOCOL)
        while True:
            frame = await asyncio.to_thread(project, store, key, cursor)
            await asyncio.wait_for(socket.send_text(frame.model_dump_json()), ACK_TIMEOUT)
            message = await asyncio.wait_for(socket.receive(), ACK_TIMEOUT)
            if message["type"] == "websocket.disconnect":
                break
            text = message.get("text")
            if not text or len(text) > 1024:
                event, code = "invalid_ack", 1008
                break
            try:
                ack = Confirmation.model_validate_json(text)
            except ValueError:
                event, code = "invalid_ack", 1008
                break
            if ack.cursor != frame.cursor or ack.observed_at != frame.observed_at:
                event, code = "wrong_ack", 1008
                break
            cursor = ack.cursor
            await asyncio.sleep(PERIOD)
    except (WebSocketDisconnect, ConnectionError):
        pass
    except asyncio.TimeoutError:
        event, code = "timeout", 1013
    except (sqlite3.Error, OSError):
        event, code = "storage", 1013
    except (ValueError, KeyError):
        event, code = "invalid_journal", 4009
    finally:
        try:
            await socket.close(code)
        except (RuntimeError, WebSocketDisconnect, OSError):
            pass
        await asyncio.to_thread(trace, store, key, permit.session, event, cursor.sequence)


def attach(router: APIRouter, get_store):
    access = Access()
    registry = Annotated[Store, Depends(get_store)]

    @router.post("/monitor/subscription", response_model=Subscription,
                 responses={403: {"description": "Unrecognized origin"}, 409: {"description": "Check cursor or journal"},
                            429: {"description": "Connection limit"}, 503: {"description": "Storage unavailable"}})
    async def subscribe(body: Resume, db: registry, origin: Annotated[str, Header()] = ""):
        if not ORIGIN.fullmatch(origin):
            raise HTTPException(403, "Local browser origin required.")
        try:
            key = await asyncio.to_thread(profile, db)
            try:
                frame = await asyncio.to_thread(project, db, key, body.cursor)
            except ValueError:
                await asyncio.to_thread(trace, db, key, secrets.token_hex(16), "rejected_cursor", None)
                raise
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "Capture storage unavailable.") from None
        except (ValueError, KeyError):
            raise HTTPException(409, "Revalidate capture profile, cursor and source.") from None
        return Subscription(frame=frame, grant=access.issue(origin, frame.cursor))

    @router.websocket("/monitor/stream")
    async def watch(socket: WebSocket):
        expected = os.getenv("Q_ENGINE_TOKEN", "")
        protocols = socket.scope.get("subprotocols", [])
        origin = socket.headers.get("origin", "")
        if (not expected or not secrets.compare_digest(socket.headers.get("x-q-engine-token", "").encode(),
                                                       expected.encode())
                or socket.scope["query_string"] or len(protocols) != 2 or protocols[0] != PROTOCOL
                or not re.fullmatch(r"grant\.[a-f0-9]{64}", protocols[1])):
            return await socket.close(1008)
        permit = access.take(protocols[1][6:], origin)
        if not permit:
            return await socket.close(1008)
        access.active += 1
        try:
            await deliver(socket, await asyncio.to_thread(get_store), permit)
        finally:
            access.active -= 1
