"""Content-addressed evidence for the local single-expiry adapter."""
import json
import platform
from hashlib import sha256
from pathlib import Path
from typing import Literal

import pydantic
import duckdb

from data.chain_partitions import publish_partition
from data.index_chain import Capture, ChainSource, Cycle, Digest, Record, Scenario
from evidence.storage import Store, canonical, digest
from monument.chain import Chain, analyze

KIND = "monument_chain_v1"
ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "data/index_chain.py", "data/chain_partitions.py", "data/synthetic_chain.py", "evidence/storage.py",
    "monument/chain.py", "monument/snapshots.py", "qresearch/index_options.py",
    "qresearch/options.py", "requirements.lock.txt",
)


class Identity(Record):
    files: dict[str, Digest]
    python: str
    pydantic_version: str
    duckdb_version: str | None = None


class Evidence(Record):
    schema_version: Literal[1]
    inputs: Capture
    source: Identity
    result: Chain


class Package(Record):
    id: Digest
    body: Evidence


class Snapshot(Record):
    id: Digest
    chain: Chain


def identity():
    return Identity(files={f: sha256((ROOT / f).read_bytes()).hexdigest() for f in SOURCES},
                    python=platform.python_version(), pydantic_version=pydantic.__version__,
                    duckdb_version=duckdb.__version__)


INSTALLED = identity()


def compute(capture: Capture):
    if identity() != INSTALLED:
        raise ValueError("Calculation files changed. Restart before capture.")
    result = analyze(capture, digest(INSTALLED.model_dump(mode="json")),
                     digest(capture.model_dump(mode="json")))
    return Evidence(schema_version=1, inputs=capture, source=INSTALLED, result=result)


def publish(store: Store, provider: ChainSource, cycle: Cycle, scenario: Scenario) -> Snapshot:
    capture = provider.snapshot(cycle, scenario)
    if capture.cycle != cycle or capture.scenario != scenario:
        raise ValueError("Provider response differs from request")
    evidence = compute(capture)
    body = evidence.model_dump(mode="json")
    key = digest(dict(kind=KIND, body=body))
    publish_partition(store, capture, evidence.result, key)
    if store.put(KIND, body) != key:
        raise ValueError("Snapshot identity changed during publication")
    return read(store, key)


def package(store: Store, key: str):
    body = store.get(key, KIND)
    return Package(id=key, body=Evidence.model_validate_json(canonical(body)))


def read(store: Store, key: str):
    saved = package(store, key)
    return Snapshot(id=key, chain=saved.body.result)


def replay(raw: bytes):
    saved = Package.model_validate_json(raw)
    payload = saved.model_dump(mode="json")
    if canonical(payload).encode() != raw or digest(dict(kind=KIND, body=payload["body"])) != saved.id:
        raise ValueError("Snapshot byte or digest mismatch")
    if saved.body.source != INSTALLED:
        raise ValueError("Replay requires the recorded source and runtime")
    actual = compute(saved.body.inputs)
    if actual != saved.body:
        raise ValueError("Recomputed chain differs")
    return saved


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Verify a local Monument chain export offline.")
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    if args.snapshot.stat().st_size > 8_000_000:
        parser.error("Snapshot too large")
    try:
        verified = replay(args.snapshot.read_bytes())
    except (ValueError, OSError):
        parser.error("Invalid snapshot, unavailable source or replay mismatch")
    result = verified.body.result
    print(json.dumps(dict(id=verified.id, verified=True, provider=result.provider,
                          usable=result.usable, expected=result.expected, execution=result.execution)))
