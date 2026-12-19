"""Synthetic rolling forecast books and separately requested immutable maturity reviews."""
from datetime import timedelta
import json
from math import exp, sqrt
from pathlib import Path
from typing import Literal

from pydantic import Field

from data.index_chain import Cycle, Digest, Instant, Record, Scenario
from data.synthetic_chain import SyntheticChain
from evidence.storage import Store, canonical, digest
from monument import forecast, snapshots, tape
from monument.forecast import Close, Match, Metrics, Prediction
from monument.intraday import Bar, MINUTE, Model, NORMAL, STEP, YEAR

BOOK = "monument_forecasts_v1"
REVIEW = "monument_forecast_review_v1"


def identity():
    return digest(dict(model=digest(Path(forecast.__file__).read_bytes()), service=digest(Path(__file__).read_bytes()),
                       tape=tape.sources(), snapshot=snapshots.identity().model_dump(mode="json")))


INSTALLED = identity()


class Request(Record):
    tape: Digest
    minute: int = Field(ge=1, le=60)
    gap: bool


class Reveal(Record):
    advance: int = Field(ge=0, le=60)


class Contract(Record):
    version: Literal[1] = 1
    classification: Literal["synthetic-replay"] = "synthetic-replay"
    execution: Literal["disabled"] = "disabled"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"
    source: Digest
    request: Request
    as_of: Instant
    band: float = forecast.BAND
    decay: float = forecast.DECAY
    window: int = forecast.WINDOW


class Book(Contract):
    path: tape.Request
    cycle: Cycle
    scenario: Scenario
    closes: tuple[Close, ...] = Field(min_length=1, max_length=60)
    predictions: tuple[Prediction, ...] = Field(min_length=4, max_length=240)


class Review(Record):
    book: Digest
    advance: int = Field(ge=0, le=60)
    through: Instant
    subsequent: tuple[Close, ...] = Field(max_length=60)
    matches: tuple[Match, ...] = Field(max_length=160)
    summary: tuple[Metrics, ...] = Field(min_length=12, max_length=12)


class Export(Record):
    id: Digest
    book: Book
    review: Review | None


class View(Contract):
    id: Digest
    book: Digest
    current: tuple[Prediction, ...]
    history: tuple[Close, ...]
    review: Review | None


def key_for(kind, value):
    return digest(dict(kind=kind, body=value.model_dump(mode="json")))


def observe(rows: tuple[Bar, ...], gap: bool):
    return tuple(Close(end=row.end, event=None, received=None, spot=None)
                 if row.spot is None or (gap and i == 17) else
                 Close(end=row.end, event=row.spot.last_event, received=row.spot.received, spot=row.spot.last)
                 for i, row in enumerate(rows, 1))


def freeze(req: Request, path: tape.Request, cycle: Cycle, scenario: Scenario, rows: tuple[Bar, ...]):
    if identity() != INSTALLED or len(rows) != req.minute:
        raise ValueError("Forecast implementation or cutoff mismatch")
    closes = observe(rows, req.gap)
    # Each rolling origin can see only its own available price history.
    predictions = tuple(p for i in range(1, len(closes)+1) for p in forecast.issue(closes[:i], INSTALLED))
    return Book(source=INSTALLED, request=req, path=path, cycle=cycle, scenario=scenario,
                as_of=closes[-1].end, closes=closes, predictions=predictions)


def continuation(model: Model, last: Close, count: int):
    """Continue the same counter-indexed synthetic spot process after sample 239, for scoring only."""
    if (not 0 <= count <= 60 or last.spot is None or last.end != model.start + 60*MINUTE
            or last.end + count*MINUTE >= min(model.expiry, model.future_expiry)):
        raise ValueError("Unsupported extension")
    level = last.spot
    variance = model.spot_vol**2 * STEP.total_seconds() / YEAR
    for i in range(240, 240+4*count):
        uniform = (int(digest([model.seed, i])[:13], 16) + .5) / 2**52
        level *= exp(sqrt(variance) * NORMAL.inv_cdf(uniform) - .5*variance)
        if i % 4 == 3:
            event = model.start + i*STEP
            yield Close(end=event+STEP, event=event, received=event+timedelta(milliseconds=40), spot=level)


def evaluate(book: Book, advance: int, model: Model, rows: tuple[Bar, ...]):
    count = len(book.closes)+advance
    if advance not in (0, *forecast.HORIZONS) or len(rows) != min(count, 60):
        raise ValueError("Unsupported review clock")
    path = observe(rows, book.request.gap)
    if path[:len(book.closes)] != book.closes:
        raise ValueError("Mismatched information set")
    if count > 60:
        path += tuple(continuation(model, path[-1], count-60))
    matches, summary = forecast.outcomes(book.predictions, path)
    return Review(book=key_for(BOOK, book), advance=advance, through=path[-1].end,
                  subsequent=path[len(book.closes):], matches=matches, summary=summary)


def view(key, book, review=None):
    return View(id=key, book=key_for(BOOK, book), source=book.source, request=book.request,
                as_of=book.as_of, history=book.closes, current=book.predictions[-4:], review=review)


def build(store: Store, req: Request):
    frame = tape.project(store, req.tape, req.minute)
    anchor = snapshots.read(store, frame.request.anchor)
    return freeze(req, frame.request, anchor.chain.cycle, anchor.chain.scenario, frame.minutes)


def persist(store, kind, value):
    data = value.model_dump(mode="json")
    key = store.put(kind, data)
    if store.get(key, kind) != data:
        raise ValueError("Forecast persistence mismatch")
    return key


def create(store: Store, req: Request):
    book = build(store, req)
    key = persist(store, BOOK, book)
    return view(key, book)


def verified(store: Store, key: str):
    raw = store.get(key, BOOK)
    book = Book.model_validate_json(canonical(raw))
    if book.source != INSTALLED or key_for(BOOK, build(store, book.request)) != key:
        raise ValueError("Forecast reconstruction failed")
    return book


def assess(store, book, advance):
    frame = tape.project(store, book.request.tape, min(60, book.request.minute+advance))
    return evaluate(book, advance, frame.model, frame.minutes)


def review(store: Store, key: str, selection: Reveal):
    # The client cannot submit prices, predictions, targets or a clock before issuance.
    book = verified(store, key)
    result = assess(store, book, selection.advance)
    return view(persist(store, REVIEW, result), book, result)


def restore(store: Store, key: str):
    with store.db() as con:
        kind = con.execute("SELECT kind FROM artifacts WHERE id=?", (key,)).fetchone()
    if kind == (BOOK,):
        return verified(store, key), None
    if kind != (REVIEW,):
        raise ValueError("Artifact unavailable or wrong type")
    saved = Review.model_validate_json(canonical(store.get(key, REVIEW)))
    book = verified(store, saved.book)
    if key_for(REVIEW, assess(store, book, saved.advance)) != key:
        raise ValueError("Score reconstruction failed")
    return book, saved


def read(store: Store, key: str):
    return view(key, *restore(store, key))


def export(store: Store, key: str):
    book, result = restore(store, key)
    return canonical(Export(id=key, book=book, review=result).model_dump(mode="json")).encode()


def replay(raw: bytes):
    saved = Export.model_validate_json(raw)
    b = saved.book
    if canonical(saved.model_dump(mode="json")).encode() != raw or b.source != INSTALLED:
        raise ValueError("Wrong encoding or version")
    fixture = SyntheticChain().snapshot(b.cycle, b.scenario)
    body = snapshots.compute(fixture)
    anchor = snapshots.Package(id=key_for(snapshots.KIND, body), body=body)
    path = tape.compute(anchor, b.path)
    if key_for(tape.KIND, path) != b.request.tape:
        raise ValueError("Unmatched tape")
    rebuilt = freeze(b.request, b.path, b.cycle, b.scenario, path.series.minutes[:b.request.minute])
    result = None
    key = key_for(BOOK, rebuilt)
    if saved.review:
        elapsed = saved.review.advance
        result = evaluate(rebuilt, elapsed, path.model, path.series.minutes[:b.request.minute+elapsed])
        key = key_for(REVIEW, result)
    check = Export(id=key, book=rebuilt, review=result)
    if canonical(check.model_dump(mode="json")).encode() != raw:
        raise ValueError("Recomputed forecast or score differs")
    return check


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Verify a synthetic spot forecast or review offline")
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        with args.file.open("rb") as stream:
            raw = stream.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("Oversized export")
        record = replay(raw)
    except (ValueError, OSError):
        parser.error("Forecast, model or review mismatch")
    print(json.dumps(dict(id=record.id, book=key_for(BOOK, record.book), verified=True,
                          classification=record.book.classification, execution=record.book.execution,
                          tape=record.book.request.tape, minute=record.book.request.minute,
                          advance=record.review.advance if record.review else None,
                          matches=len(record.review.matches) if record.review else 0)))
