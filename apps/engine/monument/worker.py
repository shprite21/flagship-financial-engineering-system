"""Bounded offline replay. Ctrl+C requests a pause after the current publication."""
import argparse
from pathlib import Path
import signal
import sqlite3
from threading import Event

from evidence.storage import Store
from monument.schedule import Plan, Recorder, inspect, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--synthetic", action="store_true", help="Start or resume the frozen fixture sequence")
    action.add_argument("--verify", action="store_true", help="Verify each receipt, source, result and partition")
    parser.add_argument("--cycle", choices=("weekly", "monthly", "all"), default="all")
    parser.add_argument("--interval-ms", type=int, default=5000, help="Playback delay between synthetic time slices")
    parser.add_argument("--budget", type=int, default=10, help="Maximum publications in this invocation")
    args = parser.parse_args()
    if args.verify and not (args.root / "evidence" / "registry.sqlite").is_file():
        parser.error("Missing evidence registry")
    stop = Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        store = Store(args.root / "evidence")
        if args.verify:
            result = inspect(store)
            verify(store, result)
        else:
            plan = Plan(cycles=args.cycle, interval_ms=args.interval_ms)
            result = Recorder(store, plan).run(stop, args.budget)
        print(result.model_dump_json())
        if result.state in ("idle", "expired", "gap"):
            raise SystemExit(1)
    except (sqlite3.Error, ValueError, OSError):
        parser.error("Cannot verify or claim this replay. Check owner, storage, plan, clock and source.")


if __name__ == "__main__":
    main()
