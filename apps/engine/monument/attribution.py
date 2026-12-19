"""Descriptive five-minute spot momentum and a separate manual sensitivity exercise."""
from fractions import Fraction
import json
from math import fsum, log, sqrt, tanh
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from data.index_chain import Digest, Instant, Record
from evidence.storage import Store, canonical, digest
from monument import forecast, forecasts

KIND = "monument_attribution_v1"
NAMES = ("Momentum", "Breadth", "Options positioning", "Futures positioning", "Sector strength")
MISSING = ("No member advances", "No aligned options activity", "No futures open interest", "No sector returns")
Weight = Annotated[int, Field(ge=0, le=100)]
Points = Annotated[int, Field(ge=-100, le=100)]


class Request(Record):
    book: Digest
    weights: list[Weight] = Field(min_length=5, max_length=5)
    example: list[Points | None] = Field(min_length=5, max_length=5)

    @model_validator(mode="after")
    def positive_total(self):
        if not sum(self.weights):
            raise ValueError("Weights must have a positive total")
        return self


class Feature(Record):
    name: str
    equation: str
    units: str
    closes: int


CATALOGUE = (
    Feature(name="simple", equation="P(t) / P(t−5) − 1", units="simple return", closes=6),
    Feature(name="change", equation="log(P(t) / P(t−5))", units="log return", closes=6),
    Feature(name="slope", equation="Σ (i−2.5) log(P(t−5+i) / P(t−5)) / 17.5, i = 0…5",
            units="log return per minute", closes=6),
    Feature(name="scale", equation="√(5 × mean(20 squared log returns ending at t−5))",
            units="five-minute log return", closes=21),
    Feature(name="momentum", equation="tanh(change / scale)", units="score from −1 to +1", closes=26),
)


class Observation(Record):
    inputs: Digest
    end: Instant
    prior_end: Instant | None
    available: int
    simple: float | None = None
    change: float | None = None
    slope: float | None = None
    scale: float | None = None
    momentum: float | None = None
    reason: Literal["warmup", "missing_close", "zero_variance", "outside_domain"] | None


def observe(prefix):
    window = prefix[-26:]
    prices = [row.spot for row in window]
    available = 0
    for price in reversed(prices):
        if price is None:
            break
        available += 1
    fields = dict(inputs=digest([row.model_dump(mode="json") for row in window]),
                  end=window[-1].end, prior_end=window[-6].end if len(window) >= 6 else None,
                  available=available)
    if available >= 6:
        levels = [log(x/prices[-6]) for x in prices[-6:]]
        fields.update(simple=prices[-1]/prices[-6]-1, change=levels[-1],
                      slope=fsum((i-2.5)*v for i, v in enumerate(levels))/17.5)
    if available < 26:
        return Observation(**fields, reason="missing_close" if None in prices else "warmup")
    changes = [log(y/x) for x, y in zip(prices, prices[1:])]
    if max(map(abs, changes)) > .05:
        return Observation(**fields, reason="outside_domain")
    variance = fsum(x*x for x in changes[:20])/20
    if variance <= forecast.FLOOR:
        return Observation(**fields, reason="zero_variance")
    scale = sqrt(5*variance)
    return Observation(**fields, scale=scale, momentum=tanh(levels[-1]/scale), reason=None)


class Term(Record):
    name: str
    value: float | None
    missing: str | None
    weight: float
    contribution: float | None


class Composite(Record):
    terms: tuple[Term, ...]
    coverage: float
    score: float | None = None
    agreement: float | None = None
    adjusted: float | None = None
    band: Literal["unavailable", "positive", "negative", "mixed"] = "unavailable"


def combine(weights, values, reasons):
    total = sum(weights)
    if len(weights) != 5 or total <= 0 or min(weights) < 0:
        raise ValueError("Invalid weights")
    terms, parts = [], []
    covered = 0
    for name, weight, raw, reason in zip(NAMES, weights, values, reasons, strict=True):
        if (raw is None) != bool(reason) or (raw is not None and not -1 <= raw <= 1):
            raise ValueError("Invalid component")
        part = None
        if raw is not None:
            covered += weight
            part = Fraction(str(raw))*weight/total
            parts.append(part)
        terms.append(Term(name=name, value=raw, missing=reason, weight=weight/total, contribution=part))
    if len(parts) != len(NAMES):
        return Composite(terms=tuple(terms), coverage=covered/total)
    net, gross = sum(parts), sum(map(abs, parts))
    agreement = abs(net)/gross if gross else Fraction(0)
    adjusted = net*agreement
    limit = Fraction(1, 5)
    return Composite(terms=tuple(terms), coverage=1., score=net, agreement=agreement, adjusted=adjusted,
                     band="positive" if adjusted >= limit else "negative" if adjusted <= -limit else "mixed")


class Study(Record):
    version: Literal[1] = 1
    source: Digest
    classification: Literal["synthetic-diagnostic"] = "synthetic-diagnostic"
    execution: Literal["disabled"] = "disabled"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"
    threshold: float = .2
    request: Request
    as_of: Instant
    catalogue: tuple[Feature, ...] = CATALOGUE
    history: tuple[Observation, ...]
    replay: Composite
    illustrative: Composite


class Export(Record):
    id: Digest
    body: Study


def identity():
    return digest([digest(Path(__file__).read_bytes()), forecasts.identity()])


INSTALLED = identity()


def calculate(req: Request, book: forecasts.Book):
    if (forecasts.key_for(forecasts.BOOK, book) != req.book or book.source != forecasts.INSTALLED
            or identity() != INSTALLED):
        raise ValueError("Mismatched forecast or calculation")
    rows = book.closes
    forecast.check_clock(rows)
    history = tuple(observe(rows[:i]) for i in range(1, len(rows)+1))
    last = history[-1]
    replay = combine(req.weights, (last.momentum, None, None, None, None), (last.reason, *MISSING))
    manual = combine(req.weights, [v/100 if v is not None else None for v in req.example],
                     [None if v is not None else "Omitted in example" for v in req.example])
    return Study(source=INSTALLED, request=req, as_of=book.as_of, history=history,
                 replay=replay, illustrative=manual)


def create(db: Store, req: Request):
    study = calculate(req, forecasts.verified(db, req.book))
    return Export(id=forecasts.persist(db, KIND, study), body=study)


def serialize(study: Study):
    result = Export(id=forecasts.key_for(KIND, study), body=study)
    return canonical(result.model_dump(mode="json")).encode()


def export(db: Store, key: str):
    stored = Study.model_validate_json(canonical(db.get(key, KIND)))
    rebuilt = calculate(stored.request, forecasts.verified(db, stored.request.book))
    if forecasts.key_for(KIND, rebuilt) != key:
        raise ValueError("Attribution mismatch")
    return serialize(rebuilt)


def replay(raw: bytes, frozen: bytes):
    if len(raw) > 500_000 or len(frozen) > 2_000_000:
        raise ValueError("Oversized input")
    study = Export.model_validate_json(raw)
    book = forecasts.replay(frozen)
    if book.review is not None or raw != serialize(calculate(study.body.request, book.book)):
        raise ValueError("Recomputed attribution differs")
    return study


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("forecasts", type=Path)
    args = parser.parse_args()
    try:
        with args.file.open("rb") as f, args.forecasts.open("rb") as b:
            result = replay(f.read(500_001), b.read(2_000_001))
    except (OSError, ValueError):
        parser.error("Invalid attribution or forecast evidence")
    print(json.dumps(dict(id=result.id, book=result.body.request.book, execution=result.body.execution,
                          verified=True, signal=result.body.signal, example=result.body.illustrative.score)))
