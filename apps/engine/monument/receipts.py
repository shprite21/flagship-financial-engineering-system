"""Receipt-cutoff aggregates for the private archive. No provider or raw row access."""
from datetime import datetime
from pathlib import Path
from typing import Literal

from data.index_chain import Digest, Instant, Record
from data.nse_fo import Report
from data.nse_identities import Timeline, Totals, prefix, reader_digest
from evidence.storage import canonical, digest
from monument import coverage

FILE = Path(__file__).with_name("nifty-receipts-v1.json")
EXPECTED = "c4f7a5db8142ef03f7333514f1b85d834560984155d50f2a5e2e5a1e3300fbfa"


class Window(Record):
    schema_version: Literal[1] = 1
    classification: Literal["retrospective-report-only"] = "retrospective-report-only"
    provider: Literal["NSE-FO"] = "NSE-FO"
    execution: Literal["disabled"] = "disabled"
    cutoff: Instant
    reader: Digest
    parser: Digest
    totals: Totals | None
    reports: tuple[Report, ...]


class Export(Record):
    id: Digest
    body: Window


def load():
    raw = FILE.read_bytes()
    if digest(raw) != EXPECTED:
        raise ValueError("Timeline digest mismatch")
    timeline = Timeline.model_validate_json(raw)
    if timeline.reader != reader_digest() or timeline.release != coverage.EXPECTED:
        raise ValueError("Reader or release mismatch")
    return timeline


def as_of(cutoff: datetime):
    timeline = load()
    audit = coverage.load()
    point = timeline.as_of(cutoff)
    visible = audit.as_of(cutoff)
    if bool(visible) != bool(point) or (point and (
        point.sessions != len(visible) or point.prefix != prefix(visible)
        or point.through != max(r.received for r in visible)
        or point.options != sum(e.calls + e.puts for r in visible for e in r.expiries)
        or point.futures != sum(len(r.futures) for r in visible)
    )):
        raise ValueError("Receipt visibility mismatch")
    body = Window(cutoff=cutoff, reader=timeline.reader, parser=audit.parser_sha256,
                  totals=point, reports=visible)
    return Export(id=digest(body.model_dump(mode="json")), body=body)


def replay(raw):
    if len(raw) > 2_000_000:
        raise ValueError("Report package too large")
    item = Export.model_validate_json(raw)
    expected = as_of(item.body.cutoff)
    if canonical(expected.model_dump(mode="json")).encode() != raw:
        raise ValueError("Dated reports differ from the pinned release")
    return expected


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Check a historical report export against the local release.")
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        with args.path.open("rb") as f:
            result = replay(f.read(2_000_001))
    except (OSError, ValueError):
        parser.error("Invalid export or different source release")
    print(canonical(dict(id=result.id, verified=True, sessions=len(result.body.reports),
                         cutoff=result.body.cutoff.isoformat(), execution=result.body.execution)))
