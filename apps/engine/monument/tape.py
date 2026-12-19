"""Persist a simulated path before display. Return only closed bars to the replay client."""
import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field

from data.index_chain import Digest, Instant, Record
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical, digest
from monument import intraday, snapshots
from monument.intraday import Bar, MINUTE, Model, Request, Sample, Series, bars, sample_path, terms

KIND = "monument_intraday_v1"


def sources():
    return digest({p.name: digest(p.read_bytes()) for p in (Path(__file__), Path(intraday.__file__))})


INSTALLED = sources()


class Evidence(Record):
    schema_version: Literal[1] = 1
    classification: Literal["synthetic-model"] = "synthetic-model"
    execution: Literal["disabled"] = "disabled"
    source: Digest
    request: Request
    anchor: snapshots.Package
    model: Model
    samples: tuple[Sample, ...] = Field(min_length=240, max_length=240)
    series: Series


class Export(Record):
    id: Digest
    body: Evidence


class Frame(Record):
    id: Digest
    classification: Literal["synthetic-model"] = "synthetic-model"
    execution: Literal["disabled"] = "disabled"
    source: Digest
    request: Request
    model: Model
    minute: int = Field(ge=1, le=60)
    cutoff: Instant
    minutes: tuple[Bar, ...]
    five: tuple[Bar, ...]


def compute(anchor: snapshots.Package, request: Request):
    if request.anchor != anchor.id or sources() != INSTALLED:
        raise ValueError("Mismatched chain or calculation files")
    snapshots.replay(canonical(anchor.model_dump(mode="json")).encode())
    supplied = anchor.body.inputs
    if supplied != SyntheticChain().snapshot(supplied.cycle, supplied.scenario):
        raise ValueError("Scenario requires a verified fixture")
    model = terms(anchor.body.result, request)
    samples = sample_path(model)
    series = Series(minutes=bars(model.start, samples, 1), five=bars(model.start, samples, 5))
    return Evidence(source=INSTALLED, request=request, anchor=anchor, model=model, samples=samples, series=series)


def create(store: Store, request: Request):
    evidence = compute(snapshots.package(store, request.anchor), request)
    key = store.put(KIND, evidence.model_dump(mode="json"))
    return project(store, key, 30)


def project(store: Store, key: str, minute: int):
    if type(minute) is not int or not 1 <= minute <= 60:
        raise ValueError("Invalid virtual clock")
    stored = store.get(key, KIND)
    if (stored.get("source") != INSTALLED or sources() != INSTALLED or
            snapshots.identity() != snapshots.INSTALLED):
        raise ValueError("The recorded calculation version is required")
    evidence = verified(canonical(dict(id=key, body=stored)).encode()).body
    cutoff = evidence.model.start + minute * MINUTE
    minutes = evidence.series.minutes[:minute]
    five = evidence.series.five[:minute // 5]
    for width, group in ((1, minutes), (5, five)):
        for i, bar in enumerate(group):
            if (bar.start != evidence.model.start + width * i * MINUTE
                    or bar.end != bar.start + width * MINUTE or bar.end > cutoff):
                raise ValueError("Incompatible bar time")
            for name in intraday.STREAMS:
                mark = getattr(bar, name)
                if mark and not bar.start <= mark.last_event <= mark.received <= bar.end:
                    raise ValueError("Bar contains future values")
    return Frame(id=key, source=evidence.source, request=evidence.request, model=evidence.model, minute=minute,
                 cutoff=cutoff, minutes=minutes, five=five)


def replay(raw: bytes):
    saved = Export.model_validate_json(raw)
    body = saved.body.model_dump(mode="json")
    if digest(dict(kind=KIND, body=body)) != saved.id or canonical(dict(id=saved.id, body=body)).encode() != raw:
        raise ValueError("Scenario byte or digest mismatch")
    if compute(saved.body.anchor, saved.body.request) != saved.body:
        raise ValueError("Recomputed path differs")
    return saved


@lru_cache(maxsize=6)
def verified(raw: bytes):
    # Only cache byte-identical verified synthetic paths. Every read still checks
    # the requesting profile, registry digest and the current source versions.
    return replay(raw)


def export(store: Store, key: str):
    raw = canonical(dict(id=key, body=store.get(key, KIND))).encode()
    replay(raw)
    return raw


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Check a synthetic Monument chart export offline")
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        with args.file.open("rb") as stream:
            raw = stream.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("Too large")
        item = replay(raw)
    except (OSError, ValueError):
        parser.error("Invalid scenario, source version or replay mismatch")
    print(json.dumps(dict(id=item.id, anchor=item.body.anchor.id, verified=True,
                          classification=item.body.classification, execution=item.body.execution,
                          samples=len(item.body.samples), minutes=len(item.body.series.minutes))))
