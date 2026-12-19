"""Versioned synthetic weekly/monthly volatility study with exact offline replay."""
import json
from pathlib import Path
from typing import Literal

from data.index_chain import Digest, Record
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical, digest
from monument import smile, snapshots

KIND = "monument_surface_v1"


def identity():
    return digest({p.name: digest(p.read_bytes()) for p in (Path(__file__), Path(smile.__file__))})


INSTALLED = identity()


class Request(Record):
    anchor: Digest


class Study(Record):
    classification: Literal["synthetic-fit"] = "synthetic-fit"
    execution: Literal["disabled"] = "disabled"
    schema_version: Literal[1] = 1
    source: Digest
    anchor: Digest
    report: smile.Report


class View(Study):
    id: Digest


class Evidence(Study):
    weekly: snapshots.Package
    monthly: snapshots.Package


class Export(Record):
    id: Digest
    body: Evidence


def compute(anchor: snapshots.Package):
    if identity() != INSTALLED:
        raise ValueError("Calculation changed. Restart before fitting.")
    snapshots.replay(canonical(anchor.model_dump(mode="json")).encode())
    chain = anchor.body.result
    provider = SyntheticChain()
    if not chain.analysis_ready or anchor.body.inputs != provider.snapshot(chain.cycle, chain.scenario):
        raise ValueError("A complete synthetic chain is required")
    other = "monthly" if chain.cycle == "weekly" else "weekly"
    # Derive the companion in memory. Only the study owns it. Do not insert
    # an artificial capture into the user's timeline or observed history.
    body = snapshots.compute(provider.snapshot(other, chain.scenario))
    key = digest(dict(kind=snapshots.KIND, body=body.model_dump(mode="json")))
    companion = snapshots.Package(id=key, body=body)
    weekly, monthly = (anchor, companion) if other == "monthly" else (companion, anchor)
    report = smile.analyze(weekly.body.result, monthly.body.result, weekly.id, monthly.id)
    return Evidence(source=INSTALLED, anchor=anchor.id, weekly=weekly, monthly=monthly, report=report)


def create(store: Store, selection: Request):
    body = compute(snapshots.package(store, selection.anchor))
    key = store.put(KIND, body.model_dump(mode="json"))
    return View(id=key, **body.model_dump(exclude={"weekly", "monthly"}))


def replay(raw: bytes):
    saved = Export.model_validate_json(raw)
    data = saved.model_dump(mode="json")
    if canonical(data).encode() != raw or digest(dict(kind=KIND, body=data["body"])) != saved.id:
        raise ValueError("Surface digest or encoding mismatch")
    body = saved.body
    anchor = body.weekly if body.anchor == body.weekly.id else body.monthly
    if canonical(compute(anchor).model_dump(mode="json")) != canonical(data["body"]):
        raise ValueError("Surface recomputation mismatch")
    return saved


def export(store: Store, key: str):
    raw = canonical(dict(id=key, body=store.get(key, KIND))).encode()
    replay(raw)
    return raw


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Recompute a synthetic Monument volatility study offline")
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        with args.file.open("rb") as stream:
            raw = stream.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ValueError("Oversized export")
        study = replay(raw)
    except (ValueError, OSError):
        parser.error("Invalid study, mismatched source or failed recomputation")
    result = study.body.report
    print(json.dumps(dict(id=study.id, verified=True, execution=study.body.execution,
                          classification=study.body.classification, anchor=study.body.anchor,
                          nodes=sum(len(f.nodes) for f in result.fits), slices=len(result.slices),
                          flags=result.flags)))
