"""Bounded process supervision for the synthetic Monument feed. No broker or network clients."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from threading import Event
from time import monotonic
from uuid import uuid4

from evidence.storage import Store, digest
from monument.schedule import ACTION, LEASE_SECONDS, Plan, Step, current, utc, verify, view
from monument.supervision import Journal, Launch, exclusive, monitor, source, stream_id

START_TIMEOUT = 25
SHUTDOWN_GRACE = 4
POLL = .25
ENGINE = Path(__file__).resolve().parents[1]
LOADED = source()


def child_environment():
    allowed = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"}
    return {**{k: v for k, v in os.environ.items() if k.upper() in allowed},
            "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}


@contextmanager
def launch(store, request):
    """Only this Popen handle can be signalled. Closing stdin also covers parent death."""
    command = [sys.executable, "-E", "-s", "-B", "-m", "monument.managed", str(store.root.resolve())]
    with subprocess.Popen(command, cwd=ENGINE, env=child_environment(), stdin=subprocess.PIPE,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
        try:
            child.stdin.write(request.model_dump_json().encode() + b"\n")
            child.stdin.flush()
            yield child
        finally:
            try:
                child.stdin.close()
            except BrokenPipeError:
                pass
            try:
                child.wait(timeout=SHUTDOWN_GRACE)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=SHUTDOWN_GRACE)


def capture_state(store):
    """Check ownership and cursor from the same read transaction, even after a release."""
    with store.db() as db:
        db.execute("BEGIN")
        status = view(db, utc())
        if status.stream is None:
            return status, None
        raw = db.execute("SELECT body FROM events WHERE artifact=? AND action=? ORDER BY seq DESC LIMIT 1",
                         (status.stream, ACTION)).fetchone()
        return status, Step.model_validate_json(raw[0]).owner


def watch(store, request, child, journal, attempt, stop):
    start = pulse = monotonic()
    claimed = False
    while child.poll() is None:
        if stop.wait(POLL):
            return "cancelled"
        now = monotonic()
        if now - pulse >= 1:
            journal.pulse()
            pulse = now
        state, owner = capture_state(store)
        if not state.current_source or not current(request.plan):
            return "invalid"
        if state.head != request.expected_head:
            if owner != request.owner or state.plan != request.plan:
                return "conflict"
            if not claimed:
                journal.append("running", attempt)
                claimed = True
            if state.state == "expired":
                return "timeout"
            if state.state != "running" and (utc() - state.heartbeat).total_seconds() >= SHUTDOWN_GRACE:
                return "timeout"
        elif now - start >= START_TIMEOUT:
            return "timeout"
    return None


def wait_for_release(store, journal, request, head, stop):
    """A dead process alone never authorizes a lease takeover."""
    start = monotonic()
    while not stop.wait(.5):
        journal.pulse()
        state, owner = capture_state(store)
        if state.head != head or (state.state == "running" and owner != request.owner):
            return "conflict"
        if not state.current_source or not current(request.plan):
            return "invalid"
        if state.state != "running":
            return None
        if monotonic() - start > LEASE_SECONDS + 1:
            return "timeout"
    return "cancelled"


def supervise(store, plan, stop, *, restarts=2, budget=10):
    with exclusive(store):
        state = monitor(store).schedule
        if (not current(plan) or source() != LOADED or not state.current_source
                or (state.stream and state.stream != stream_id(plan))):
            raise ValueError("Frozen source or plan mismatch")
        if state.state == "running":
            raise ValueError("Active recorder")
        verify(store, state)
        if state.state == "complete":
            return monitor(store)
        journal = Journal(store, plan, restarts, budget)
        limit = len(state.receipts) + budget
        for attempt in range(1, restarts + 2):
            journal.append("starting", attempt)
            if stop.is_set():
                return journal.append("stopped", attempt, "cancelled")
            request = Launch(plan=plan, owner=digest(uuid4().bytes), source=LOADED,
                             expected_head=state.head, budget=limit - len(state.receipts))
            try:
                with launch(store, request) as child:
                    reason = watch(store, request, child, journal, attempt, stop)
                code = child.returncode
                state, owner = capture_state(store)
                if state.head != request.expected_head and (owner != request.owner or state.plan != plan):
                    return journal.append("failed", attempt, "conflict", code)
                if reason in ("conflict", "invalid") or code in (65, 74):
                    failure = reason if reason in ("conflict", "invalid") else ("storage" if code == 74 else "invalid")
                    return journal.append("failed", attempt, failure, code)
                if state.state == "gap" or code == 66:
                    return journal.append("failed", attempt, "gap", code)
                if (source() != LOADED or not current(plan) or len(state.receipts) > limit):
                    return journal.append("failed", attempt, "invalid", code)
                verify(store, state)
                if state.state == "complete":
                    return journal.append("complete", attempt, ("exit" if code else reason), code)
                if reason == "cancelled" or stop.is_set():
                    return journal.append("stopped", attempt, "cancelled", code)
                if state.state == "paused" and len(state.receipts) == limit:
                    return journal.append("paused", attempt, ("exit" if code else reason), code)
                # Only an unexpected exit or watchdog timeout is restartable.
                if not code and reason != "timeout":
                    return journal.append("failed", attempt, "invalid", code)
                reason = reason or "exit"
                if attempt > restarts or len(state.receipts) >= limit:
                    return journal.append("failed", attempt, reason, code)
                journal.append("waiting", attempt, reason, code)
                failure = wait_for_release(store, journal, request, state.head, stop)
                if failure:
                    return journal.append("stopped" if failure == "cancelled" else "failed", attempt, failure)
            except (OSError, sqlite3.Error):
                return journal.append("failed", attempt, "storage")
            except (ValueError, subprocess.TimeoutExpired):
                return journal.append("failed", attempt, "invalid")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--synthetic", action="store_true", required=True)
    parser.add_argument("--cycle", choices=("all", "weekly", "monthly"), default="all")
    parser.add_argument("--interval-ms", type=int, default=5000)
    parser.add_argument("--budget", type=int, choices=range(1, 11), default=10)
    parser.add_argument("--restarts", type=int, choices=range(4), default=2)
    args = parser.parse_args()
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    try:
        plan = Plan(cycles=args.cycle, interval_ms=args.interval_ms)
        result = supervise(Store(args.root / "evidence"), plan, stop, restarts=args.restarts, budget=args.budget)
        print(result.model_dump_json())
        if result.schedule.state != "complete" and result.supervisor.latest.phase != "paused":
            raise SystemExit(1)
    except (OSError, sqlite3.Error, ValueError):
        parser.error("Cannot supervise this profile. Verify storage, owner, plan, clock and source.")


if __name__ == "__main__":
    main()
