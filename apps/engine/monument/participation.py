"""Immutable, paired, synthetic constituent experiments and canonical replay."""
import json
from pathlib import Path
from typing import Literal

from data import index_members, synthetic_breadth
from data.index_chain import Digest, Record
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical, digest
from monument import breadth, snapshots

KIND = "monument_breadth_v1"


def identity():
    paths = [Path(m.__file__) for m in (index_members, synthetic_breadth, breadth)] + [Path(__file__)]
    return digest({p.name: digest(p.read_bytes()) for p in paths})


INSTALLED = identity()


class Request(Record):
    anchor: Digest
    late: bool


class Case(Record):
    shape: synthetic_breadth.Shape
    inputs: index_members.Universe
    result: breadth.Result


class Study(Record):
    version: Literal[1] = 1
    classification: Literal["synthetic-breadth"] = "synthetic-breadth"
    execution: Literal["disabled"] = "disabled"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"
    source: Digest
    request: Request
    cases: tuple[Case, Case]


class Evidence(Study):
    snapshot: snapshots.Package


class Export(Record):
    id: Digest
    body: Evidence


class View(Record):
    id: Digest
    body: Study


def compute(anchor: snapshots.Package, late: bool):
    if identity() != INSTALLED:
        raise ValueError("Restart with the recorded source")
    snapshots.replay(canonical(anchor.model_dump(mode="json")).encode())
    chain = anchor.body.result
    if not chain.analysis_ready or anchor.body.inputs != SyntheticChain().snapshot(chain.cycle, chain.scenario):
        raise ValueError("A verified, complete chain is required")
    cases = []
    for shape in ("broad","concentrated"):
        inputs = synthetic_breadth.generate(chain.cutoff, chain.spot.value, shape, late)
        cases.append(Case(shape=shape, inputs=inputs, result=breadth.analyze(inputs)))
    return Evidence(snapshot=anchor, request=Request(anchor=anchor.id, late=late),
                    source=INSTALLED, cases=tuple(cases))


def view(key, body):
    return View(id=key, body=Study(**body.model_dump(exclude={"snapshot"})))


def create(store: Store, request: Request):
    body = compute(snapshots.package(store,request.anchor), request.late)
    data = body.model_dump(mode="json")
    key = store.put(KIND, data)
    if store.get(key, KIND) != data:
        raise ValueError("Stored study mismatch")
    return view(key, body)


def replay(raw: bytes):
    if len(raw) > 2_000_000:
        raise ValueError("Oversized study")
    saved = Export.model_validate_json(raw)
    data = saved.model_dump(mode="json")
    if canonical(data).encode() != raw or digest(dict(kind=KIND,body=data["body"])) != saved.id:
        raise ValueError("Noncanonical or altered study")
    expected = compute(saved.body.snapshot,saved.body.request.late)
    if canonical(expected.model_dump(mode="json")) != canonical(data["body"]):
        raise ValueError("Breadth reconstruction failed")
    return saved


def export(store: Store, key: str):
    raw = canonical(dict(id=key,body=store.get(key,KIND))).encode()
    replay(raw)
    return raw


def read(store: Store, key: str):
    saved = replay(canonical(dict(id=key,body=store.get(key,KIND))).encode())
    return view(key,saved.body)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file",type=Path)
    args = parser.parse_args()
    try:
        with args.file.open("rb") as stream:
            study = replay(stream.read(2_000_001))
    except (OSError,ValueError):
        parser.error("Invalid breadth study or mismatched source")
    print(json.dumps(dict(id=study.id, anchor=study.body.request.anchor, execution=study.body.execution,
                          signal=study.body.signal, late=study.body.request.late, verified=True,
                          advances=[c.result.total.advances for c in study.body.cases])))
