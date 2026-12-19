"""NIFTY identities scoped to one final report and actual archive receipt, never to a continuous listing."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import groupby
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from data.index_chain import Count, Digest, Instant, Record
from data.nse_fo import Coverage, Report, read_report
from evidence.storage import digest


class Identity(Record):
    provider: Literal["NSE-FO"] = "NSE-FO"
    parent: Literal["NIFTY"] = "NIFTY"
    session: date
    received: Instant
    archive: Digest
    identity_map: Digest
    token: int = Field(gt=0, le=999_999_999_999_999)
    kind: Literal["IDF", "IDO"]
    expiry: date
    strike: Decimal | None
    side: Literal["CE", "PE"] | None
    lot: int = Field(gt=0)
    execution: Literal["disabled"] = "disabled"
    classification: Literal["retrospective-report-only"] = "retrospective-report-only"

    @model_validator(mode="after")
    def check_terms(self):
        if (self.expiry < self.session or self.received.date() < self.session
                or (self.kind == "IDO") != (self.side is not None)
                or (self.side is None) != (self.strike is None)
                or self.strike is not None and self.strike <= 0):
            raise ValueError("Invalid report terms")
        return self

    def terms_id(self):
        # Equal reported terms are useful for comparison. They cannot establish listing continuity.
        return digest(self.model_dump(mode="json", include={"provider", "parent", "kind", "expiry",
                                                             "strike", "side", "lot"}))

    def version_id(self):
        return digest(self.model_dump(mode="json"))


def checked_map(directory: Path, report: Report):
    root = directory.resolve(strict=True)
    path = root / report.archive
    if (path.is_symlink() or not path.resolve(strict=True).is_relative_to(root)
            or path.stat().st_size > 64_000_000):
        raise ValueError("Invalid local archive")
    raw = path.read_bytes()
    if digest(raw) != report.archive:
        raise ValueError("Report digest mismatch")
    actual, mapping = read_report(raw, report.session, report.received)
    if actual != report:
        raise ValueError("Report or dated map changed")
    return raw, mapping


def resolve(directory: Path, release: Coverage, session: date, token: int, cutoff: datetime):
    if type(token) is not int or not 0 < token < 10**15 or type(session) is not date:
        raise ValueError("Supply one exact session and positive instrument ID")
    # No file read or fallback to a nearby date if the report was not available.
    eligible = [r for r in release.as_of(cutoff) if r.session == session]
    if len(eligible) != 1:
        raise LookupError("Session unavailable at cutoff")
    report, = eligible
    _, mapping = checked_map(directory, report)
    if token not in mapping:
        raise LookupError("ID absent from the dated report")
    expiry, strike, side, lot = mapping[token]
    return Identity(session=session, received=report.received, archive=report.archive,
                    identity_map=report.identity_map, token=token, kind="IDO" if side else "IDF",
                    expiry=date.fromisoformat(expiry), strike=Decimal(strike) if side else None,
                    side=side or None, lot=lot)


class Totals(Record):
    through: Instant
    sessions: Count
    options: Count
    futures: Count
    distinct_tokens: Count
    reused_tokens: Count
    distinct_terms: Count
    multiple_ids: Count
    prefix: Digest

    @model_validator(mode="after")
    def check_counts(self):
        if (not self.sessions or not self.distinct_tokens or not self.distinct_terms
                or self.reused_tokens > self.distinct_tokens or self.multiple_ids > self.distinct_terms
                or max(self.distinct_tokens, self.distinct_terms) > self.options + self.futures):
            raise ValueError("Invalid receipt totals")
        return self


class Timeline(Record):
    schema_version: Literal[1] = 1
    classification: Literal["retrospective-report-only"] = "retrospective-report-only"
    execution: Literal["disabled"] = "disabled"
    provider: Literal["NSE-FO"] = "NSE-FO"
    reader: Digest
    release: Digest
    points: tuple[Totals, ...] = Field(min_length=1, max_length=366)

    @model_validator(mode="after")
    def ordered(self):
        for a, b in zip(self.points, self.points[1:]):
            if (b.through <= a.through or b.sessions <= a.sessions or b.options <= a.options
                    or b.futures <= a.futures or b.distinct_tokens < a.distinct_tokens
                    or b.reused_tokens < a.reused_tokens or b.distinct_terms < a.distinct_terms
                    or b.multiple_ids < a.multiple_ids):
                raise ValueError("Non-monotone receipt history")
        return self

    def as_of(self, cutoff: datetime):
        if not isinstance(cutoff, datetime) or cutoff.utcoffset() != timedelta(0):
            raise ValueError("UTC cutoff required")
        return next((p for p in reversed(self.points) if p.through <= cutoff), None)


def reader_digest():
    return digest(Path(__file__).read_bytes())


def prefix(reports):
    return digest(sorted((str(r.session), r.received.isoformat(), r.archive, r.identity_map) for r in reports))


def build(release: Coverage, get_mapping):
    # Ingest the actual receipt order. Simultaneous files become visible together.
    by_token, by_terms = defaultdict(set), defaultdict(set)
    seen, points = [], []
    options = futures = reused = multiple = 0
    ordered = sorted(release.reports, key=lambda r: (r.received, r.session))
    for through, group in groupby(ordered, key=lambda r: r.received):
        for report in group:
            mapping = get_mapping(report)
            n = sum(e.calls + e.puts for e in report.expiries)
            if (digest(sorted(mapping.items())) != report.identity_map or len(mapping) != n + len(report.futures)
                    or sum(not row[2] for row in mapping.values()) != len(report.futures)):
                raise ValueError("Dated identity map mismatch")
            for token, terms in mapping.items():
                if len(by_token[token]) == 1 and terms not in by_token[token]:
                    reused += 1
                if len(by_terms[terms]) == 1 and token not in by_terms[terms]:
                    multiple += 1
                by_token[token].add(terms)
                by_terms[terms].add(token)
            seen.append(report)
            options += n
            futures += len(report.futures)
        points.append(Totals(through=through, sessions=len(seen), options=options, futures=futures,
                             distinct_tokens=len(by_token), reused_tokens=reused, distinct_terms=len(by_terms),
                             multiple_ids=multiple, prefix=prefix(seen)))
    if (len(by_token), reused) != (release.distinct_tokens, release.reused_tokens):
        raise ValueError("Published ID totals disagree")
    return Timeline(reader=reader_digest(), release=digest(release.model_dump(mode="json")), points=tuple(points))
