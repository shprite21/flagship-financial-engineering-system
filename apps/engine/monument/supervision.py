"""Durable offline supervisor records, separate from the immutable capture journal."""
from contextlib import contextmanager
from datetime import datetime
import os
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import Field

from data.index_chain import Count, Digest, Instant, Record
from evidence.storage import canonical, digest
from monument.schedule import PLAN, Plan, Status, utc, view

KIND = "monument_supervision_v1"
ACTION = "monument_monitor_v1"
STALE_SECONDS = 8
Phase = Literal["starting", "running", "waiting", "paused", "complete", "stopped", "failed"]
Reason = Literal["exit", "timeout", "gap", "conflict", "invalid", "storage", "cancelled"]


def source():
    return digest({name: digest(Path(__file__).with_name(name).read_bytes())
                   for name in ("supervision.py", "supervisor.py", "managed.py")})


class Policy(Record):
    schema_version: Literal[1] = 1
    stream: Digest
    source: Digest
    invocation: Digest
    restarts: int = Field(ge=0, le=3)
    budget: int = Field(ge=1, le=10)


class Launch(Record):
    plan: Plan
    owner: Digest
    expected_head: Digest | None
    source: Digest
    budget: int = Field(ge=1, le=10)


class Entry(Record):
    run: Digest
    sequence: Count
    previous: Digest
    at: Instant
    phase: Phase
    attempt: int = Field(ge=1, le=4)
    reason: Reason | None
    head: Digest | None
    return_code: int | None


class Health(Record):
    run: Digest
    policy: Policy
    latest: Entry
    heartbeat: Instant
    expired: bool
    current_source: bool
    last_incident: Entry | None


class Monitor(Record):
    schedule: Status
    supervisor: Health | None


@contextmanager
def exclusive(store):
    """Local OS lock, automatically released when the supervising process exits."""
    path = store.root / "monument-supervisor.lock"
    if path.is_symlink() or path.resolve().parent != store.root.resolve():
        raise ValueError("Invalid supervisor lock")
    with path.open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_NB | fcntl.LOCK_EX)
        except OSError:
            raise ValueError("Supervisor already active or lock unavailable") from None
        yield


def stream_id(plan):
    return digest(dict(kind=PLAN, body=plan.model_dump(mode="json")))


def health(db, now):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='monument_watch'").fetchone():
        if db.execute("SELECT 1 FROM events WHERE action=? LIMIT 1", (ACTION,)).fetchone():
            raise ValueError("Supervisor history detached")
        return None
    row = db.execute("SELECT run,seq,head,beat FROM monument_watch WHERE id=1").fetchone()
    if not row:
        raise ValueError("Missing supervisor head")
    run, count, head, beat = row
    doc = db.execute("SELECT body FROM artifacts WHERE id=? AND kind=?", (run, KIND)).fetchone()
    if not doc:
        raise ValueError("Missing supervisor policy")
    policy = Policy.model_validate_json(doc[0])
    if digest(dict(kind=KIND, body=policy.model_dump(mode="json"))) != run:
        raise ValueError("Supervisor policy mismatch")
    previous, last, incident = run, None, None
    for seq, (raw, stamp) in enumerate(db.execute(
            "SELECT body,created FROM events WHERE artifact=? AND action=? ORDER BY seq", (run, ACTION)), 1):
        step = Entry.model_validate_json(raw)
        if (step.run != run or step.sequence != seq or step.previous != previous or step.at.isoformat() != stamp
                or step.at > now or step.attempt > policy.restarts + 1 or (last and step.at < last.at)):
            raise ValueError("Invalid supervisor sequence")
        if not last:
            valid = step.phase == "starting" and step.attempt == 1
        elif step.phase == "starting":
            valid = last.phase == "waiting" and step.attempt == last.attempt + 1
        else:
            valid = (last.phase in ("starting", "running", "waiting") and step.attempt == last.attempt
                     and (step.phase not in ("running", "waiting") or last.phase != "waiting")
                     and (step.phase != "running" or last.phase == "starting"))
        if not valid:
            raise ValueError("Invalid supervisor transition")
        if step.reason and step.reason != "cancelled":
            incident = step
        previous, last = digest(step.model_dump(mode="json")), step
    if not last or count != last.sequence or head != previous:
        raise ValueError("Supervisor head mismatch")
    heartbeat = datetime.fromisoformat(beat)
    if (heartbeat.tzinfo is None or heartbeat.utcoffset().total_seconds() or heartbeat < last.at
            or heartbeat > now):
        raise ValueError("Supervisor clock mismatch")
    expired = (last.phase in ("starting", "running", "waiting")
               and (now - heartbeat).total_seconds() >= STALE_SECONDS)
    return Health(run=run, policy=policy, latest=last, heartbeat=heartbeat, expired=expired,
                  current_source=policy.source == source(), last_incident=incident)


def monitor(store, clock=utc):
    with store.db() as db:
        db.execute("BEGIN")
        now = clock()
        return Monitor(schedule=view(db, now), supervisor=health(db, now))


class Journal:
    def __init__(self, store, plan, restarts, budget):
        self.store = store
        self.policy = Policy(stream=stream_id(plan), source=source(), invocation=digest(uuid4().bytes),
                             restarts=restarts, budget=budget)
        self.run = store.put(KIND, self.policy.model_dump(mode="json"))
        self.seq, self.previous = 0, self.run

    def append(self, phase, attempt, reason=None, code=None):
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            now = utc()
            last = health(db, now)
            if self.seq and (not last or last.run != self.run or last.latest.sequence != self.seq):
                raise ValueError("Supervisor head changed")
            if last and now < last.heartbeat:
                raise ValueError("Supervisor clock reversed")
            snapshot = view(db, now)
            entry = Entry(run=self.run, sequence=self.seq+1, previous=self.previous, at=now, phase=phase,
                          attempt=attempt, reason=reason, head=snapshot.head, return_code=code)
            body = entry.model_dump(mode="json")
            db.execute("""CREATE TABLE IF NOT EXISTS monument_watch(
                id INTEGER PRIMARY KEY CHECK(id=1), run TEXT, seq INTEGER, head TEXT, beat TEXT)""")
            db.execute("INSERT INTO events(artifact, action, body, created) VALUES(?,?,?,?)",
                       (self.run, ACTION, canonical(body), now.isoformat()))
            db.execute("INSERT OR REPLACE INTO monument_watch VALUES(1,?,?,?,?)",
                       (self.run, entry.sequence, digest(body), now.isoformat()))
            checked = health(db, now)
        self.previous, self.seq = digest(body), entry.sequence
        return Monitor(schedule=snapshot, supervisor=checked)

    def pulse(self):
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            now = utc()
            result = health(db, now)
            if (not result or result.run != self.run or not result.current_source or result.expired
                    or result.latest.phase not in ("starting", "running", "waiting")
                    or result.latest.sequence != self.seq):
                raise ValueError("Supervisor lost ownership or source")
            db.execute("UPDATE monument_watch SET beat=? WHERE id=1", (now.isoformat(),))
