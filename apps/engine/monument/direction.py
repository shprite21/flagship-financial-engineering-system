"""Immutable, preregistered synthetic direction research with prediction-before-outcome replay."""
import json
from pathlib import Path
import platform
from typing import Literal

import numpy as np
import pydantic
import scipy

from data import direction_panel as source
from data.index_chain import Digest, Instant, Record
from evidence.storage import Store, canonical, digest
from monument import direction_model as model, direction_scores as scores
from monument import variance

KIND = "monument_direction_study_v1"
PROTOCOL = "monument_direction_protocol_v1"
PREDICTION = "monument_direction_issue_v1"
RULES = Path(__file__).with_name("direction-protocol-v1.json")
REGISTERED = "875d1cc7afcab7ee629b404e201bfa1b64f97dce4e9f163140692022074eff42"
LIMIT = 12_000_000
FILES = ("data/direction_panel.py","monument/direction.py","monument/direction_model.py",
         "monument/direction_scores.py","monument/direction-protocol-v1.json")


def identity():
    return digest(dict(files={p:digest((RULES.parents[1]/p).read_bytes()) for p in FILES},
                       python=platform.python_version(), scipy=scipy.__version__, numpy=np.__version__,
                       pydantic=pydantic.__version__, shared=variance.identity()))


INSTALLED = identity()


class Request(Record):
    scenario: source.Scenario
    window: Literal["rolling", "expanding"]


class Study(Record):
    version: Literal[1] = 1
    execution: Literal["disabled"] = "disabled"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"
    classification: Literal["synthetic-direction"] = "synthetic-direction"
    source: Digest
    protocol: Digest
    request: Request
    training: tuple[model.Training, ...]
    matches: tuple[scores.Match, ...]
    summary: tuple[scores.Summary, scores.Summary]


class Evidence(Record):
    design: dict
    known_from: Instant
    effective_from: Instant
    effective_until: Instant
    members: tuple[str, ...]
    weights: tuple[float, ...]
    panels: tuple[source.Panel, ...]
    study: Study


class View(Record):
    id: Digest
    body: Study


def compute(req: Request, store=None):
    design = json.loads(RULES.read_bytes())
    if (identity()!=INSTALLED or digest(design)!=REGISTERED or tuple(design["models"])!=model.ARMS
            or {k:tuple(v) for k,v in design["features"].items()}!=model.GROUPS):
        raise ValueError("Unexpected direction design or source")
    protocol = variance.record(store, PROTOCOL, design)
    panels, rows, training, matches = [], [], [], []
    info = digest(["direction-input-v1",req.model_dump()])
    pending = None
    for panel in source.generate(req.scenario):
        row = model.observe(panel, panels[-1] if panels else None, rows)
        if pending:
            matches.append(scores.match(*pending, panel))
        panels.append(panel)
        rows.append(row)
        info = digest([info,panel.model_dump(mode="json")])
        if panel.number<model.START or panel.number==source.TOTAL:
            continue
        if (panel.number-model.START)%model.REFIT==0:
            training.append(model.train(rows, req.window))
            fit_id = digest(training[-1].model_dump(mode="json"))
        issue = model.Issue(source=INSTALLED,protocol=protocol,inputs=info,training=fit_id,
                            origin=row,due=panel.expiry,estimates=model.predict(rows,training[-1]))
        key = variance.record(store, PREDICTION, issue.model_dump(mode="json"))
        pending = key,issue
    if len(panels)!=320 or len(matches)!=160 or len(training)!=8:
        raise ValueError("Incomplete direction trial")
    result = Study(source=INSTALLED,protocol=protocol,request=req,training=tuple(training),matches=tuple(matches),
                   summary=tuple(scores.summarize(matches,s) for s in ("validation","reserved")))
    return Evidence(design=design,known_from=source.close_time(-1),effective_from=source.close_time(0),
                    effective_until=source.close_time(source.TOTAL+1),members=source.NAMES[1:],
                    weights=tuple(source.WEIGHT),panels=tuple(panels),study=result)


def create(store: Store, req: Request):
    data = compute(req,store)
    return View(id=variance.record(store,KIND,data.model_dump(mode="json")),body=data.study)


def replay(raw: bytes):
    if len(raw)>LIMIT:
        raise ValueError("Oversized direction file")
    try:
        data = json.loads(raw)
        request = Request.model_validate(data["body"]["study"]["request"])
    except (KeyError,TypeError,RecursionError) as exc:
        raise ValueError("Invalid direction evidence") from exc
    expected = compute(request)
    body = expected.model_dump(mode="json")
    key = digest(dict(kind=KIND,body=body))
    if raw!=canonical(dict(id=key,body=body)).encode():
        raise ValueError("Direction reconstruction mismatch")
    return View(id=key,body=expected.study)


def checked(store: Store, key: str):
    raw = canonical(dict(id=key,body=store.get(key,KIND))).encode()
    view = replay(raw)
    if store.get(view.body.protocol,PROTOCOL)!=json.loads(RULES.read_bytes()):
        raise ValueError("Protocol mismatch")
    for m in view.body.matches:
        if store.get(m.id,PREDICTION)!=m.issue.model_dump(mode="json"):
            raise ValueError("Issue mismatch")
    return view, raw


def read(store: Store, key: str):
    return checked(store,key)[0]


def export(store: Store, key: str):
    return checked(store,key)[1]


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file",type=Path)
    args = parser.parse_args()
    try:
        with args.file.open("rb") as f:
            result = replay(f.read(LIMIT+1))
    except (OSError,ValueError,KeyError,TypeError,RecursionError):
        parser.error("Invalid direction study or mismatched source")
    print(json.dumps(dict(id=result.id,verified=True,signal=result.body.signal,execution=result.body.execution,
                          issues=len(result.body.matches),common=[s.common for s in result.body.summary])))
