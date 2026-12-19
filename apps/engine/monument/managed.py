"""Private synthetic recorder child. EOF on the parent's pipe requests a safe pause."""
import os
from pathlib import Path
import sqlite3
import sys
from threading import Event, Thread

from evidence.storage import Store
from monument.schedule import Recorder, inspect
from monument.supervision import Launch, source


def watch_parent(stop):
    try:
        os.read(0, 1)
    finally:
        stop.set()


def main():
    if len(sys.argv) != 2 or sys.stdin.isatty():
        return 65
    try:
        line = sys.stdin.buffer.readline(4096)
        if not line.endswith(b"\n"):
            return 65
        request = Launch.model_validate_json(line)
        if source() != request.source:
            return 65
        store = Store(Path(sys.argv[1]))
        if inspect(store).head != request.expected_head:
            return 65
        stop = Event()
        Thread(target=watch_parent, args=(stop,), daemon=True).start()
        recorder = Recorder(store, request.plan)
        recorder.owner = request.owner
        status = recorder.run(stop, request.budget)
        return 0 if status.state in ("complete", "paused") else 66
    except ValueError:
        return 65
    except (sqlite3.Error, OSError):
        return 74


if __name__ == "__main__":
    raise SystemExit(main())
