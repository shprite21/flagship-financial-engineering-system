"""Run and independently replay a registered one-session synthetic variance study."""
import json
from pathlib import Path
import platform
from typing import Literal

import numpy as np
import pydantic
import scipy
import statsmodels

from data import variance_sessions as sessions
from data.index_chain import Digest,Instant,Record
from evidence.storage import Store,canonical,digest
from monument import session_variance as model, variance_scores as scores

PROTOCOL="monument_variance_protocol_v1"
PREDICTION="monument_variance_issue_v1"
KIND="monument_variance_study_v1"
LIMIT=8_000_000
ROOT=Path(__file__).resolve().parents[1]
RULES=Path(__file__).with_name("variance-protocol-v1.json")
REGISTERED="c776bd9c764244768f87ca1ef467063a56cbed41f88b380e2f304039abb4d828"
SOURCES=("data/index_chain.py","data/variance_sessions.py","data/index_members.py","data/synthetic_breadth.py",
         "data/correlation_panel.py","data/synthetic_chain.py","evidence/storage.py","requirements.lock.txt",
         "qresearch/econometrics.py","qresearch/modeling.py","qresearch/research_validation.py",
         "qresearch/coverage.py","qresearch/risk_simulation.py","qresearch/index_options.py","qresearch/options.py",
         "monument/dependence.py","monument/implied_dependence.py","monument/session_variance.py",
         "monument/variance_scores.py","monument/variance.py","monument/variance-protocol-v1.json")


def identity():
    return digest(dict(files={p:digest((ROOT/p).read_bytes()) for p in SOURCES},python=platform.python_version(),
                       numpy=np.__version__,scipy=scipy.__version__,pydantic=pydantic.__version__,
                       statsmodels=statsmodels.__version__))


INSTALLED=identity()


class Request(Record):
    window: model.Window
    scenario: sessions.Scenario


class Study(Record):
    version: Literal[1]=1
    execution: Literal["disabled"]="disabled"
    signal: Literal["NO SIGNAL"]="NO SIGNAL"
    classification: Literal["synthetic-walk-forward"]="synthetic-walk-forward"
    source: Digest
    protocol: Digest
    request: Request
    formations: tuple[model.Formation,...]
    matches: tuple[scores.Match,...]
    summary: tuple[scores.Summary,scores.Summary]


class Evidence(Record):
    design: dict
    known_from: Instant
    effective_from: Instant
    effective_until: Instant
    members: tuple[str,...]
    weights: tuple[float,...]
    days: tuple[sessions.Session,...]
    study: Study


class Export(Record):
    id: Digest
    body: Evidence


class View(Record):
    id: Digest
    body: Study


def record(store, kind, data):
    key=digest(dict(kind=kind,body=data))
    if store is not None:
        if store.put(kind,data)!=key or store.get(key,kind)!=data:
            raise ValueError("Variance study storage mismatch")
    return key


def compute(req: Request,store=None):
    design=json.loads(RULES.read_bytes())
    if identity()!=INSTALLED or digest(design)!=REGISTERED or tuple(design["models"])!=model.ARMS:
        raise ValueError("Unknown protocol or source version")
    protocol=record(store,PROTOCOL,design)
    days=[]
    ids=[]

    def stream():
        for d in sessions.generate(req.scenario):
            days.append(d)
            yield d

    def save(issue):
        ids.append(record(store,PREDICTION,issue.model_dump(mode="json")))

    rows,formations,issues=model.issue_days(stream(),req.window,INSTALLED,protocol,save)
    if len(rows)!=sessions.TOTAL or len(issues)!=160 or len(formations)!=8:
        raise ValueError("Truncated trial")
    matched=tuple(scores.match(key,i,row) for key,i,row in zip(ids,issues,rows[model.START:],strict=True))
    summary=tuple(scores.summarize(matched,s) for s in ("validation","reserved"))
    study=Study(source=INSTALLED,request=req,protocol=protocol,formations=formations,matches=matched,summary=summary)
    return Evidence(design=design,known_from=sessions.close_time(-1),effective_from=sessions.close_time(0),
                    effective_until=sessions.close_time(sessions.TOTAL+1),members=sessions.NAMES[1:],
                    weights=tuple(sessions.WEIGHT),days=tuple(days),study=study)


def create(store: Store,req: Request):
    result=compute(req,store)
    key=record(store,KIND,result.model_dump(mode="json"))
    return View(id=key,body=result.study)


def replay(raw: bytes):
    if len(raw)>LIMIT:
        raise ValueError("Oversized variance study")
    saved=Export.model_validate_json(raw)
    body=saved.body.model_dump(mode="json")
    if digest(dict(kind=KIND,body=body))!=saved.id or canonical(dict(id=saved.id,body=body)).encode()!=raw:
        raise ValueError("Altered study")
    expected=compute(saved.body.study.request)
    if canonical(expected.model_dump(mode="json"))!=canonical(body):
        raise ValueError("Variance study reconstruction failed")
    return saved


def checked(store: Store,key: str):
    raw=canonical(dict(id=key,body=store.get(key,KIND))).encode()
    saved=replay(raw)
    if store.get(saved.body.study.protocol,PROTOCOL)!=saved.body.design:
        raise ValueError("Protocol mismatch")
    for row in saved.body.study.matches:
        if store.get(row.id,PREDICTION)!=row.issue.model_dump(mode="json"):
            raise ValueError("Forecast mismatch")
    return saved,raw


def read(store: Store,key: str):
    return View(id=key,body=checked(store,key)[0].body.study)


def export(store: Store,key: str):
    return checked(store,key)[1]


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path",type=Path)
    args=parser.parse_args()
    try:
        with args.path.open("rb") as f:
            value=replay(f.read(LIMIT+1))
    except (OSError,ValueError):
        parser.error("Invalid variance study or mismatched source")
    study=value.body.study
    print(json.dumps(dict(id=value.id,verified=True,execution=study.execution,signal=study.signal,
                          protocol=study.protocol,scenario=study.request.scenario,window=study.request.window,
                          common=[s.common for s in study.summary],issues=len(study.matches))))
