"""Synthetic constituent correlation study and strict reconstruction from a chain anchor."""
import json
from pathlib import Path
from typing import Literal

import numpy as np

from data import correlation_panel as panel, index_members, synthetic_breadth
from data.index_chain import Digest, Instant, Record
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical, digest
from monument import dependence as risk, implied_dependence as iv, snapshots

KIND = "monument_correlation_v1"
LIMIT = 2_500_000


def identity():
    paths = [Path(m.__file__) for m in (index_members, synthetic_breadth, panel, risk, iv)] + [Path(__file__)]
    return digest(dict(files={p.name:digest(p.read_bytes()) for p in paths}, numpy=np.__version__))


INSTALLED = identity()


class Request(Record):
    anchor: Digest
    shape: synthetic_breadth.Shape
    stress: panel.Stress
    shrink: bool
    simulation: risk.Simulation


class Frame(Record):
    start: Instant
    end: Instant
    inputs: Digest
    risk: risk.Risk
    matrix: risk.Matrix | None
    terms: tuple[iv.Term,iv.Term,iv.Term]


class Study(Record):
    version: Literal[1] = 1
    classification: Literal["synthetic-atm-proxy"] = "synthetic-atm-proxy"
    execution: Literal["disabled"] = "disabled"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"
    source: Digest
    request: Request
    assets: tuple[panel.Asset,...]
    frames: tuple[Frame,...]
    curve: risk.Curve


class Evidence(Record):
    study: Study
    snapshot: snapshots.Package
    universe: index_members.Universe
    inputs: panel.Panel


class Export(Record):
    id: Digest
    body: Evidence


class View(Record):
    id: Digest
    body: Study


def analyze(data: panel.Panel, shrink: bool):
    for i,book in enumerate(data.books):
        window = data.history[i:i+21]
        prices = np.array([[m.price if m else np.nan for m in c.values] for c in window])
        result,matrix = risk.realized(data.assets,prices,shrink)
        terms = iv.analyze(data.assets,window[-1],book,matrix)
        inputs = digest(dict(weights=[a.model_dump(mode="json") for a in data.assets],
                             prices=[c.model_dump(mode="json") for c in window],
                             quotes=book.model_dump(mode="json")))
        yield Frame(start=window[0].end,end=book.end,inputs=inputs,risk=result,matrix=matrix,terms=terms)


def compute(anchor: snapshots.Package, request: Request):
    if identity()!=INSTALLED or request.anchor!=anchor.id:
        raise ValueError("Source or anchor mismatch")
    snapshots.replay(canonical(anchor.model_dump(mode="json")).encode())
    chain = anchor.body.result
    if not chain.analysis_ready or anchor.body.inputs!=SyntheticChain().snapshot(chain.cycle,chain.scenario):
        raise ValueError("A complete synthetic chain is required")
    universe = synthetic_breadth.generate(chain.cutoff,chain.spot.value,request.shape,request.stress=="late")
    inputs = panel.generate(universe,chain.rate,request.stress)
    study = Study(source=INSTALLED,request=request,assets=inputs.assets,curve=risk.simulate(request.simulation),
                  frames=tuple(analyze(inputs,request.shrink)))
    return Evidence(study=study,snapshot=anchor,universe=universe,inputs=inputs)


def create(store: Store, request: Request):
    body = compute(snapshots.package(store,request.anchor),request)
    data = body.model_dump(mode="json")
    key = store.put(KIND,data)
    if store.get(key,KIND)!=data:
        raise ValueError("Stored study mismatch")
    return View(id=key,body=body.study)


def replay(raw: bytes):
    if len(raw)>LIMIT:
        raise ValueError("Oversized study")
    saved = Export.model_validate_json(raw)
    data = saved.model_dump(mode="json")
    if canonical(data).encode()!=raw or digest(dict(kind=KIND,body=data["body"]))!=saved.id:
        raise ValueError("Altered study")
    expected = compute(saved.body.snapshot,saved.body.study.request)
    if canonical(expected.model_dump(mode="json"))!=canonical(data["body"]):
        raise ValueError("Correlation reconstruction failed")
    return saved


def checked(store: Store, key: str):
    raw = canonical(dict(id=key,body=store.get(key,KIND))).encode()
    return replay(raw),raw


def read(store: Store, key: str):
    return View(id=key,body=checked(store,key)[0].body.study)


def export(store: Store, key: str):
    return checked(store,key)[1]


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file",type=Path)
    args = parser.parse_args()
    try:
        with args.file.open("rb") as stream:
            package = replay(stream.read(LIMIT+1))
    except (OSError,ValueError):
        parser.error("Invalid correlation study or mismatched source")
    result = package.body.study
    print(json.dumps(dict(id=package.id,anchor=result.request.anchor,execution=result.execution,
                          signal=result.signal,verified=True,stress=result.request.stress,
                          shape=result.request.shape,shrink=result.request.shrink,
                          implied=[t.implied for t in result.frames[-1].terms],sigma=result.curve.sigma)))
