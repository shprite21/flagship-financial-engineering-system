"""One bounded, resumable, explicitly synthetic replay schedule per research profile."""
import json
import random
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from typing import Literal
from uuid import uuid4

from pydantic import Field

from data.chain_partitions import BRONZE, manifest_for, verify_file
from data.index_chain import Count, Cycle, Digest, Instant, Record, Scenario
from data.synthetic_chain import STEPS, SyntheticChain
from evidence.storage import canonical, digest
from monument.snapshots import INSTALLED, identity, package, publish, replay

PLAN = "monument_schedule_v1"
ACTION = "monument_step_v1"
LEASE_SECONDS = 12
MAX_ATTEMPTS = 3


def worker_digest():
    return digest({name: digest(Path(__file__).with_name(name).read_bytes())
                   for name in ("schedule.py", "worker.py")})


WORKER = worker_digest()
SOURCE = digest(INSTALLED.model_dump(mode="json"))


class Plan(Record):
    schema_version: Literal[1] = 1
    provider: Literal["synthetic-v1"] = "synthetic-v1"
    cycles: Literal["weekly", "monthly", "all"] = "all"
    interval_ms: int = Field(default=5000, ge=100, le=60000)
    worker: Digest = WORKER
    source: Digest = SOURCE

    def slots(self):
        cycles = ("weekly", "monthly") if self.cycles == "all" else (self.cycles,)
        return [(cycle, step) for step in STEPS for cycle in cycles]


class Receipt(Record):
    snapshot: Digest
    partition: Digest
    cutoff: Instant
    recorded: Instant
    cycle: Cycle
    scenario: Scenario
    expected: Count
    received: Count
    usable: Count
    watermark: Count


class Step(Record):
    stream: Digest
    seq: Count
    previous: Digest
    owner: Digest
    at: Instant
    action: Literal["start", "resume", "takeover", "retry", "saved", "gap", "pause", "complete"]
    cursor: Count
    receipt: Receipt | None = None
    delay_ms: Count = 0


class Status(Record):
    state: Literal["idle", "running", "expired", "paused", "gap", "complete"]
    stream: Digest | None = None
    plan: Plan | None = None
    heartbeat: Instant | None = None
    head: Digest | None = None
    sequence: Count = 0
    retries: Count = 0
    interruptions: Count = 0
    total: Count = 0
    receipts: tuple[Receipt, ...] = ()
    current_source: bool = True
    execution: Literal["disabled"] = "disabled"


def utc():
    return datetime.now(timezone.utc)


def current(plan):
    return (plan.worker == WORKER == worker_digest()
            and plan.source == SOURCE and identity() == INSTALLED)


def view(db, now):
    """Validate the append-only stream against its transactionally committed head."""
    row = None
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='monument_lease'").fetchone():
        row = db.execute("SELECT stream,head,owner,beat FROM monument_lease WHERE id=1").fetchone()
    if not row:
        if db.execute("SELECT 1 FROM events WHERE action=? LIMIT 1", (ACTION,)).fetchone():
            raise ValueError("Schedule head missing")
        return Status(state="idle")
    stream, head, owner, beat = row
    raw = db.execute("SELECT body FROM artifacts WHERE id=? AND kind=?", (stream, PLAN)).fetchone()
    if not raw or digest(dict(kind=PLAN, body=json.loads(raw[0]))) != stream:
        raise ValueError("Schedule identity mismatch")
    plan = Plan.model_validate_json(raw[0])
    slots = plan.slots()
    previous, cursor, retries, interruptions, seq = stream, 0, 0, 0, 0
    last = None
    receipts = []
    for body, stamp in db.execute("SELECT body,created FROM events WHERE artifact=? AND action=? ORDER BY seq",
                                  (stream, ACTION)):
        step = Step.model_validate_json(body)
        seq += 1
        if (step.stream != stream or step.seq != seq or step.previous != previous or step.cursor != cursor
                or step.at.isoformat() != stamp or (last and step.at < last.at)
                or (step.action == "saved") != bool(step.receipt)):
            raise ValueError("Invalid schedule sequence")
        if not last:
            allowed = {"start"}
        elif last.action == "complete":
            allowed = set()
        elif last.action in ("gap", "pause"):
            allowed = {"resume"}
        else:
            allowed = {"takeover", "complete", "gap"} if cursor == len(slots) else {
                "saved", "takeover", "retry", "gap", "pause"}
        if step.action not in allowed or (last and step.action not in ("takeover", "resume")
                                         and step.owner != last.owner):
            raise ValueError("Invalid schedule transition")
        if step.receipt:
            r = step.receipt
            if ((r.cycle, r.scenario) != slots[cursor] or r.recorded != step.at
                    or not r.usable <= r.received <= r.expected or r.expected == 0
                    or any(x.cycle == r.cycle and (x.cutoff >= r.cutoff or x.watermark >= r.watermark)
                           for x in receipts)):
                raise ValueError("Out of order capture")
            receipts.append(r)
            cursor += 1
        retries += step.action == "retry"
        interruptions += step.action in ("takeover", "gap")
        previous, last = digest(step.model_dump(mode="json")), step
    heartbeat = datetime.fromisoformat(beat)
    if heartbeat.tzinfo is None or heartbeat.utcoffset().total_seconds() != 0:
        raise ValueError("Invalid heartbeat clock")
    if (not last or head != previous or heartbeat < last.at or now < heartbeat
            or owner != (None if last.action in ("complete", "gap", "pause") else last.owner)):
        raise ValueError("Schedule head or clock mismatch")
    running = "expired" if (now - heartbeat).total_seconds() >= LEASE_SECONDS else "running"
    state = {"complete": "complete", "gap": "gap", "pause": "paused"}.get(last.action, running)
    return Status(state=state, stream=stream, head=head, plan=plan, heartbeat=heartbeat,
                  sequence=seq, retries=retries, interruptions=interruptions, total=len(slots),
                  receipts=tuple(receipts), current_source=current(plan))


def inspect(store, clock=utc):
    with store.db() as db:
        db.execute("BEGIN")
        return view(db, clock())


def verify(store, status):
    """Recheck all three layers before resuming or certifying a finished replay."""
    if not status.current_source:
        raise ValueError("Schedule source changed")
    for receipt in status.receipts:
        saved = replay(canonical(package(store, receipt.snapshot).model_dump(mode="json")).encode())
        manifest = manifest_for(store, saved.id)
        if not manifest or manifest["sha256"] != receipt.partition:
            raise ValueError("Schedule manifest mismatch")
        verify_file(store, manifest)
        chain = saved.body.result
        if (digest(store.get(manifest["bronze"], BRONZE)) != chain.input_sha256
                or manifest["rows"] != chain.expected or manifest["watermark"] != chain.watermark
                or manifest["source"] != chain.source_sha256 or manifest["rights"] != chain.rights
                or manifest["provider"] != chain.provider
                or chain.source_sha256 != status.plan.source
                or make_receipt(saved.id, chain, manifest, receipt.recorded) != receipt):
            raise ValueError("Schedule receipt mismatch")


def make_receipt(key, chain, manifest, at):
    return Receipt(snapshot=key, partition=manifest["sha256"], cutoff=chain.cutoff, recorded=at,
                   cycle=chain.cycle, scenario=chain.scenario, expected=chain.expected,
                   received=chain.received, usable=chain.usable, watermark=chain.watermark)


class Recorder:
    def __init__(self, store, plan, clock=utc):
        self.store, self.plan, self.clock = store, plan, clock
        self.owner = digest(uuid4().bytes)
        self.key = digest(dict(kind=PLAN, body=plan.model_dump(mode="json")))

    def transition(self, action, snapshot=None, delay=0):
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            now = self.clock()
            if action == "claim":
                db.execute("""CREATE TABLE IF NOT EXISTS monument_lease(
                    id INTEGER PRIMARY KEY CHECK(id=1), stream TEXT NOT NULL, head TEXT NOT NULL,
                    owner TEXT, beat TEXT NOT NULL)""")
            status = view(db, now)
            if status.stream and status.stream != self.key:
                raise ValueError("Different frozen schedule. Use the original settings or a new profile.")
            if not current(self.plan) or not status.current_source:
                raise ValueError("Schedule source changed")
            if action == "claim":
                if status.state == "complete":
                    return status
                if status.state == "running":
                    raise ValueError("Another recorder owns the schedule")
                db.execute("INSERT OR IGNORE INTO artifacts VALUES(?,?,?,?)",
                           (self.key, PLAN, canonical(self.plan.model_dump(mode="json")), now.isoformat()))
                action = {"idle": "start", "expired": "takeover"}.get(status.state, "resume")
            else:
                owner = db.execute("SELECT owner FROM monument_lease WHERE id=1").fetchone()
                if status.state != "running" or not owner or owner[0] != self.owner:
                    raise ValueError("Recorder lost lease")
                if action == "heartbeat":
                    db.execute("UPDATE monument_lease SET beat=? WHERE id=1", (now.isoformat(),))
                    return
            receipt = None
            if snapshot:
                if snapshot.chain.source_sha256 != self.plan.source:
                    raise ValueError("Unexpected capture version")
                manifest = manifest_for(self.store, snapshot.id)
                if not manifest:
                    raise ValueError("Capture missing manifest")
                receipt = make_receipt(snapshot.id, snapshot.chain, manifest, now)
            step = Step(stream=self.key, previous=status.head or self.key, seq=status.sequence + 1,
                        owner=self.owner, at=now, action=action, cursor=len(status.receipts),
                        receipt=receipt, delay_ms=delay)
            body = step.model_dump(mode="json")
            db.execute("INSERT INTO events(artifact,action,body,created) VALUES(?,?,?,?)",
                       (self.key, ACTION, canonical(body), now.isoformat()))
            owner = None if action in ("complete", "pause", "gap") else self.owner
            db.execute("INSERT OR REPLACE INTO monument_lease VALUES(1,?,?,?,?)",
                       (self.key, digest(body), owner, now.isoformat()))
            return view(db, now)

    def wait(self, stop, delay_ms):
        while delay_ms:
            chunk = min(delay_ms, 1000)
            if stop.wait(chunk / 1000):
                return False
            self.transition("heartbeat")
            delay_ms -= chunk
        return not stop.is_set()

    def run(self, stop: Event, budget=10):
        if type(budget) is not int or not 1 <= budget <= 10:
            raise ValueError("Invalid snapshot budget")
        status = self.transition("claim")
        try:
            verify(self.store, status)
        except (OSError, ValueError, sqlite3.Error):
            if status.state != "complete":
                self.transition("gap")
            raise
        if status.state == "complete":
            return status
        start = len(status.receipts)
        for index, (cycle, scenario) in enumerate(self.plan.slots()[start:], start):
            if stop.is_set() or index - start >= budget:
                return self.transition("pause")
            # One playback interval between time slices. Expiries at the same cutoff are adjacent.
            if index > start and scenario != status.receipts[-1].scenario:
                if not self.wait(stop, self.plan.interval_ms):
                    return self.transition("pause")
            for attempt in range(MAX_ATTEMPTS):
                self.transition("heartbeat")
                try:
                    snapshot = publish(self.store, SyntheticChain(), cycle, scenario)
                except (OSError, sqlite3.OperationalError):
                    if attempt + 1 == MAX_ATTEMPTS:
                        return self.transition("gap")
                    delay = 250 * 2**attempt + random.randrange(101)
                    self.transition("retry", delay=delay)
                    if not self.wait(stop, delay):
                        return self.transition("pause")
                except ValueError:
                    self.transition("gap")
                    raise
                else:
                    status = self.transition("saved", snapshot=snapshot)
                    break
        return self.transition("complete")
