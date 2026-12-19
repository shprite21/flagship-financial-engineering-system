"""Six-pillar synthetic macro release context. Never a signal, forecast, or live feed."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import fmean, stdev
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, model_validator

from data.index_chain import Digest, Identifier, Instant, Record, require_utc
from evidence.storage import canonical, digest

Pillar = Literal["monetary_policy", "inflation", "yield_curve", "economic_growth",
                 "fx_and_capital_flows", "business_cycle"]
PILLARS = (
    "monetary_policy", "inflation", "yield_curve", "economic_growth",
    "fx_and_capital_flows", "business_cycle",
)
Value = Annotated[float, Field(ge=-1e9, le=1e9)]
TRAIN_MIN = 4
TRAIN_MAX = 12
LIMIT = 131_072
KIND = "macro_event_context_v1"
ANCHOR = datetime(2026, 12, 17, 8, 0, tzinfo=timezone.utc)


class Series(Record):
    key: Identifier
    pillar: Pillar
    unit: Literal["percent", "basis_points", "currency_index", "index_points"]
    adjustment: Literal["none", "seasonally_adjusted"]
    transform: Literal["level", "year_over_year_percent", "term_spread"]
    max_period_age_days: int = Field(ge=1, le=366)


class Receipt(Record):
    published: Instant
    known: Instant

    @model_validator(mode="after")
    def chronology(self):
        if self.published > self.known:
            raise ValueError("An observation cannot be known before it was published")
        return self


class Consensus(Receipt):
    value: Value


class Print(Receipt):
    value: Value


class Event(Record):
    id: Identifier
    series: Identifier
    period_end: date
    scheduled: Instant
    schedule_known: Instant
    consensus: tuple[Consensus, ...] = Field(default=(), max_length=16)
    prints: tuple[Print, ...] = Field(default=(), max_length=16)
    cancellation: Receipt | None = None

    @model_validator(mode="after")
    def chronology(self):
        if self.schedule_known > self.scheduled or self.period_end > self.scheduled.date():
            raise ValueError("Calendar clock precedes its known timestamp or reference period")
        if self.cancellation and self.prints:
            raise ValueError("An event cannot be both published and cancelled")
        if self.cancellation and self.cancellation.published < self.schedule_known:
            raise ValueError("Cannot cancel an unknown calendar event")
        for rows in (self.consensus, self.prints):
            if any(r.published < self.schedule_known for r in rows):
                raise ValueError("Observation precedes the schedule notice")
            if any(a.published >= b.published or a.known > b.known
                   for a, b in zip(rows, rows[1:])):
                raise ValueError("Duplicate, unordered, or backward-known vintage")
        if self.prints and self.prints[0].published < self.scheduled:
            raise ValueError("Early/unscheduled first releases are not supported by this protocol")
        return self


class Archive(Record):
    source: Literal["synthetic-fixture-v1"] = "synthetic-fixture-v1"
    precision: Literal["exact-utc-instant"] = "exact-utc-instant"
    series: tuple[Series, ...] = Field(min_length=1, max_length=6)
    events: tuple[Event, ...] = Field(max_length=192)

    @model_validator(mode="after")
    def coverage(self):
        ids = {s.key for s in self.series}
        if len(ids) != len(self.series) or len({s.pillar for s in self.series}) != len(ids):
            raise ValueError("Use at most one versioned representative series per pillar")
        if len({e.id for e in self.events}) != len(self.events):
            raise ValueError("Duplicate event identifier")
        if len({(e.series, e.period_end) for e in self.events}) != len(self.events):
            raise ValueError("Duplicate period for a series")
        if len({(e.series, e.scheduled) for e in self.events}) != len(self.events):
            raise ValueError("Ambiguous same-series schedule")
        if any(e.series not in ids for e in self.events):
            raise ValueError("Unknown event series")
        return self


class EventTiming(Record):
    id: Identifier
    period_end: date
    scheduled: Instant
    schedule_known: Instant
    cancellation: Receipt | None = None


class Surprise(Record):
    raw: float
    z_score: float | None
    training_ids: tuple[Identifier, ...] = Field(max_length=TRAIN_MAX)
    training_mean: float | None
    training_sd: float | None
    reason: Literal["insufficient_training", "constant_history"] | None


class Context(Record):
    pillar: Pillar
    series: Series | None
    status: Literal["unavailable", "scheduled", "awaiting_release", "cancelled", "released", "stale"]
    event: EventTiming | None = None
    next_event: EventTiming | None = None
    expectation: Consensus | None = None
    first: Print | None = None
    latest: Print | None = None
    cancellation: Receipt | None = None
    period_age_days: int | None = Field(default=None, ge=0)
    first_release_age_seconds: float | None = Field(default=None, ge=0)
    latest_publication_age_seconds: float | None = Field(default=None, ge=0)
    latest_known_age_seconds: float | None = Field(default=None, ge=0)
    surprise: Surprise | None = None
    reason: Literal["no_series", "no_known_calendar_event", "no_pre_release_expectation"] | None = None


class View(Record):
    classification: Literal["synthetic-event-context"] = "synthetic-event-context"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"
    execution: Literal["disabled"] = "disabled"
    precision: Literal["exact-utc-instant"] = "exact-utc-instant"
    source: Digest
    cutoff: Instant
    pillars: tuple[Context, ...] = Field(min_length=6, max_length=6)


class Export(Record):
    id: Digest
    body: View


def identity():
    return digest(Path(__file__).read_bytes())


def timing(event, cutoff):
    cancellation = event.cancellation
    return EventTiming(id=event.id, period_end=event.period_end,
                       scheduled=event.scheduled, schedule_known=event.schedule_known,
                       cancellation=cancellation if cancellation and cancellation.known <= cutoff else None)


def expected(event, cutoff):
    """Freeze consensus before the originally scheduled release, never at the print receipt."""
    choices = [r for r in event.consensus if r.known <= cutoff and r.known < event.scheduled]
    return choices[-1] if choices else None


def surprise_for(event, peers):
    first = event.prints[0]
    exp = expected(event, first.published)
    if exp is None:
        return None
    raw = first.value-exp.value
    past = []
    for candidate in peers:
        if candidate.period_end >= event.period_end or not candidate.prints:
            continue
        prior = candidate.prints[0]
        # The current release is the formation origin. A previously published
        # print whose receipt arrived after the origin is ineligible for training.
        if prior.known >= first.published:
            continue
        est = expected(candidate, prior.published)
        if est is not None:
            past.append((prior.known, candidate.id, prior.value-est.value))
    history = sorted(past)[-TRAIN_MAX:]
    ids, values = tuple(r[1] for r in history), [r[2] for r in history]
    common = dict(raw=raw, training_ids=ids, z_score=None, training_mean=None, training_sd=None)
    if len(values) < TRAIN_MIN:
        return Surprise(**common, reason="insufficient_training")
    mu, sd = fmean(values), stdev(values)
    if sd <= 1e-12:
        return Surprise(**{**common, "training_mean": mu, "training_sd": sd}, reason="constant_history")
    return Surprise(**{**common, "z_score": (raw-mu)/sd, "training_mean": mu, "training_sd": sd}, reason=None)


def context_for(series, events, cutoff, pillar):
    if series is None:
        return Context(pillar=pillar, series=None, status="unavailable", reason="no_series")
    peers = sorted((e for e in events if e.series == series.key and e.schedule_known <= cutoff),
                   key=lambda e: (e.scheduled, e.id))
    due = [e for e in peers if e.scheduled <= cutoff]
    # Calendar availability is independent of whether actual values were received.
    ahead = [e for e in peers if e.scheduled > cutoff]
    if not due and not ahead:
        return Context(pillar=pillar, series=series, status="unavailable", reason="no_known_calendar_event")
    event = due[-1] if due else ahead[0]
    remaining = ahead if due else ahead[1:]
    base = dict(pillar=pillar, series=series, event=timing(event, cutoff),
                next_event=timing(remaining[0], cutoff) if remaining else None,
                expectation=expected(event, cutoff))
    if event.cancellation and event.cancellation.known <= cutoff:
        return Context(**base, status="cancelled", cancellation=event.cancellation)
    if event.scheduled > cutoff:
        return Context(**base, status="scheduled")
    prints = [p for p in event.prints if p.known <= cutoff]
    if not prints:
        # Never fill the newest scheduled period with a value from an older one.
        return Context(**base, status="awaiting_release")
    first, latest = prints[0], prints[-1]
    age = (cutoff.date()-event.period_end).days
    surprise = surprise_for(event, peers)
    return Context(**base, status="stale" if age > series.max_period_age_days else "released",
                   first=first, latest=latest, period_age_days=age,
                   first_release_age_seconds=(cutoff-first.published).total_seconds(),
                   latest_publication_age_seconds=(cutoff-latest.published).total_seconds(),
                   latest_known_age_seconds=(cutoff-latest.known).total_seconds(),
                   surprise=surprise, reason="no_pre_release_expectation" if surprise is None else None)


def as_of(archive, cutoff):
    require_utc(cutoff)
    series = {s.pillar: s for s in archive.series}
    return View(source=identity(), cutoff=cutoff, precision=archive.precision, pillars=tuple(
        context_for(series.get(pillar), archive.events, cutoff, pillar) for pillar in PILLARS))


def fixture():
    metadata = (
        ("SIM:POLICY", "percent", "none", "level"),
        ("SIM:CPI", "percent", "none", "year_over_year_percent"),
        ("SIM:CURVE", "basis_points", "none", "term_spread"),
        ("SIM:GDP", "percent", "seasonally_adjusted", "year_over_year_percent"),
        ("SIM:FX", "currency_index", "none", "level"),
        ("SIM:CYCLE", "index_points", "seasonally_adjusted", "level"),
    )
    series = tuple(Series(key=key, pillar=pillar, unit=unit, adjustment=adjustment, transform=transform,
                          max_period_age_days=20 if pillar == "business_cycle" else 45)
                   for pillar, (key, unit, adjustment, transform) in zip(PILLARS, metadata, strict=True))
    history = (.1, .3, -.2, .4, .2, -.1, .5)
    events = []
    for j, s in enumerate(series):
        for i, news in enumerate(history):
            if (j, i) == (5, 6):
                continue
            at = ANCHOR-timedelta(days=30*(6-i))
            prior = Consensus(value=2.+j, published=at-timedelta(hours=12), known=at-timedelta(hours=11))
            # A value published late is intentionally kept in the archive but never in consensus.
            leaked = Consensus(value=99., published=at+timedelta(minutes=1), known=at+timedelta(minutes=2))
            first = Print(value=prior.value+news, published=at,
                          known=at+timedelta(minutes=45 if (j, i) == (1, 6) else 5))
            revised_at = at+timedelta(days=2)
            revised = Print(value=first.value+.7, published=revised_at, known=revised_at+timedelta(minutes=10))
            cancellation = (Receipt(published=at, known=at+timedelta(minutes=5))
                            if (j, i) == (3, 6) else None)
            events.append(Event(
                id=s.key+f":{i+1}", series=s.key, period_end=(at-timedelta(days=15)).date(),
                scheduled=at, schedule_known=at-timedelta(days=7),
                consensus=(leaked,) if (j, i) == (2, 6) else (prior, leaked),
                prints=() if cancellation or (j, i) == (4, 6) else (first, revised),
                cancellation=cancellation,
            ))
    return Archive(series=series, events=tuple(events))


def issue(cutoff):
    view = as_of(fixture(), cutoff)
    key = digest({"kind": KIND, "body": view.model_dump(mode="json")})
    return Export(id=key, body=view)


def replay(raw):
    if len(raw) > LIMIT:
        raise ValueError("Oversized context export")
    stored = Export.model_validate_json(raw)
    reproduced = issue(stored.body.cutoff)
    if stored != reproduced or raw != canonical(reproduced.model_dump(mode="json")).encode():
        raise ValueError("Context source, values or canonical bytes do not match")
    return stored


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--at", help="UTC timestamp for a synthetic as-of view")
    choice.add_argument("--replay", type=Path, help="Verify a saved canonical JSON view")
    parser.add_argument("--out", type=Path, help="Create a canonical JSON file; only with --at")
    args = parser.parse_args()
    if args.replay and args.out:
        parser.error("--out requires --at")
    try:
        if args.replay:
            with args.replay.open("rb") as f:
                verified = replay(f.read(LIMIT+1))
            print(canonical({"id": verified.id, "verified": True, "execution": "disabled"}))
        else:
            view = issue(TypeAdapter(Instant).validate_python(args.at, strict=False))
            raw = canonical(view.model_dump(mode="json")).encode()
            if args.out:
                with args.out.open("xb") as file:
                    file.write(raw)
            else:
                print(raw.decode(), end="")
    except (OSError, ValueError) as error:
        parser.exit(2, f"Macro context: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
