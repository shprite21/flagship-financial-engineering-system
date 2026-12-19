"""Export and replay the two capture journals without touching a live profile."""
from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Literal

from pydantic import Field

from data.index_chain import Digest, Instant, Record
from evidence.storage import canonical, digest
from monument import channel, schedule

MAX_EVENTS = 4096
MAX_BYTES = 4_194_304


def version():
    return digest(Path(__file__).read_bytes())


INSTALLED = version()


class Journals(Record):
    schema_version: Literal[1] = 1
    scope: Literal["research.monument.capture"] = channel.SCOPE
    verifier: Digest
    observed_at: Instant
    cursor: channel.Cursor
    schedule: schedule.Status
    changes: tuple[channel.Transition, ...] = Field(min_length=1, max_length=MAX_EVENTS)
    session_head: Digest
    sessions: tuple[channel.SessionEvent, ...] = Field(max_length=MAX_EVENTS)


class Archive(Record):
    id: Digest
    body: Journals


class LimitExceeded(ValueError):
    pass


def _check_sessions(body):
    previous = body.cursor.channel
    last = None
    started, closed = {}, set()
    for i, e in enumerate(body.sessions, 1):
        if (e.sequence != i or e.previous != previous or e.channel != body.cursor.channel
                or (last and last > e.at) or e.at > body.observed_at
                or (e.cursor is None) != (e.event == "rejected_cursor")
                or (e.cursor and (e.cursor > len(body.changes) or body.changes[e.cursor-1].step.at > e.at))
                or e.session in closed):
            raise ValueError("Invalid session history")
        if e.event in ("connected", "rejected_cursor"):
            if e.session in started:
                raise ValueError("Duplicate session")
            if e.event == "connected":
                started[e.session] = e.cursor
            else:
                closed.add(e.session)
        else:
            if e.session not in started or e.cursor < started[e.session]:
                raise ValueError("Invalid closing cursor")
            closed.add(e.session)
        previous, last = digest(e.model_dump(mode="json")), e.at
    if previous != body.session_head:
        raise ValueError("Invalid session head")
    # An abrupt exit can leave a session without a close record. Never infer liveness.
    return len(started.keys() - closed)


def _rebuild(body):
    """Run the authoritative state machine over a disposable, isolated SQLite projection."""
    status = body.schedule
    if not status.plan or not status.heartbeat or not status.current_source:
        raise ValueError("Missing or stale plan")
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE artifacts(id,kind,body);
            CREATE TABLE events(seq INTEGER PRIMARY KEY, artifact,action,body,created);
            CREATE TABLE monument_lease(id,stream,head,owner,beat);
        """)
        db.execute("INSERT INTO artifacts VALUES(?,?,?)",
                   (status.stream, schedule.PLAN, canonical(status.plan.model_dump(mode="json"))))
        for change in body.changes:
            step = change.step
            data = step.model_dump(mode="json")
            if step.stream != status.stream or change.event_id != digest(data):
                raise ValueError("Divergent capture event")
            db.execute("INSERT INTO events(artifact,action,body,created) VALUES(?,?,?,?)",
                       (step.stream, schedule.ACTION, canonical(data), step.at.isoformat()))
        last = body.changes[-1].step
        owner = None if last.action in ("complete", "pause", "gap") else last.owner
        db.execute("INSERT INTO monument_lease VALUES(1,?,?,?,?)",
                   (status.stream, status.head, owner, status.heartbeat.isoformat()))
        if schedule.view(db, body.observed_at) != status:
            raise ValueError("Rebuilt state mismatch")


def replay(raw: bytes):
    if len(raw) > MAX_BYTES:
        raise LimitExceeded("Archive too large")
    archive = Archive.model_validate_json(raw)
    body = archive.body
    if (canonical(archive.model_dump(mode="json")).encode() != raw
            or archive.id != digest(body.model_dump(mode="json"))
            or body.cursor.sequence != body.schedule.sequence or body.cursor.head != body.schedule.head
            or not body.verifier == INSTALLED == version()
            or not body.cursor.source == channel.INSTALLED == channel.version()):
        raise ValueError("Archive identity, source or cursor mismatch")
    _rebuild(body)
    unmatched = _check_sessions(body)
    return dict(id=archive.id, verified=True, head=body.cursor.head, sequence=body.cursor.sequence,
                receipts=len(body.schedule.receipts), session_events=len(body.sessions),
                sessions_without_close=unmatched, state=body.schedule.state, execution=body.schedule.execution)


def export(store, expected):
    with store.db() as db:
        db.execute("BEGIN")
        key = channel._profile(db)
        if not key:
            raise LookupError("No channel")
        head, latest = channel.trace_head(db, key)
        now = schedule.utc()
        status = schedule.view(db, now)
        if not status.head or expected != status.head:
            raise ValueError("Capture changed")
        if status.sequence > MAX_EVENTS or (latest and latest.sequence > MAX_EVENTS):
            raise LimitExceeded("Journal too large")
        changes, sessions = [], []
        for raw, in db.execute("SELECT body FROM events WHERE artifact=? AND action=? ORDER BY seq",
                               (status.stream, schedule.ACTION)):
            step = schedule.Step.model_validate_json(raw)
            changes.append(channel.Transition(event_id=digest(step.model_dump(mode="json")), step=step))
        for raw, stamp in db.execute("SELECT body,created FROM events WHERE artifact=? AND action=? ORDER BY seq LIMIT ?",
                                     (key, channel.TRACE, MAX_EVENTS + 1)):
            event = channel.SessionEvent.model_validate_json(raw)
            if event.model_dump(mode="json")["at"] != stamp:
                raise ValueError("Session timestamp mismatch")
            sessions.append(event)
    cursor = channel.Cursor(channel=key, source=channel.INSTALLED, sequence=status.sequence, head=status.head)
    body = Journals(verifier=INSTALLED, observed_at=now, cursor=cursor, schedule=status,
                    changes=tuple(changes), sessions=tuple(sessions), session_head=head)
    archive = Archive(id=digest(body.model_dump(mode="json")), body=body)
    raw = canonical(archive.model_dump(mode="json")).encode()
    replay(raw)
    return raw


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Verify a Monument capture log and reconstruct its schedule offline.")
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        with args.archive.open("rb") as f:
            print(canonical(replay(f.read(MAX_BYTES + 1))))
    except (OSError, ValueError, sqlite3.Error):
        parser.error("Invalid capture log, changed source or replay mismatch")
