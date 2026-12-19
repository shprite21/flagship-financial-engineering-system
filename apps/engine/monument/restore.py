"""Restore only byte-identical Monument synthetic exports without accepting raw file uploads."""
from pathlib import Path
from typing import Literal

from data.index_chain import Cycle, Digest, Record, Scenario
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, digest
from monument.snapshots import KIND, Package, Snapshot, compute, publish

MAX_BYTES = 8_000_000


class Restore(Record):
    provider: Literal["synthetic-v1"]
    cycle: Cycle
    scenario: Scenario
    id: Digest
    file_sha256: Digest


def restore(store: Store, selected: Restore) -> Snapshot:
    fixture = SyntheticChain()
    evidence = compute(fixture.snapshot(selected.cycle, selected.scenario))
    body = evidence.model_dump(mode="json")
    key = digest(dict(kind=KIND, body=body))
    if selected.id != key or digest(dict(id=key, body=body)) != selected.file_sha256:
        raise ValueError("Export differs from this installation's synthetic fixture")
    result = publish(store, fixture, selected.cycle, selected.scenario)
    if result.id != key:
        raise ValueError("Restored snapshot changed during publication")
    return result


def restore_file(store: Store, path: Path) -> Snapshot:
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Export too large")
    package = Package.model_validate_json(raw)
    source = package.body.inputs
    return restore(store, Restore(provider=source.provider, cycle=source.cycle, scenario=source.scenario,
                                  id=package.id, file_sha256=digest(raw)))


if __name__ == "__main__":
    import argparse
    import json
    import sqlite3

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--root", required=True, type=Path, help="Destination FES profile directory")
    args = parser.parse_args()
    try:
        item = restore_file(Store(args.root / "evidence"), args.snapshot)
    except (ValueError, OSError, sqlite3.Error):
        parser.error("Restore failed. Check the unmodified export, recorded runtime and destination profile.")
    print(json.dumps(dict(id=item.id, provider=item.chain.provider, restored=True, execution=item.chain.execution)))
