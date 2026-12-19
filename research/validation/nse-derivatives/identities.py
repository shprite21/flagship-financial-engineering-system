"""Rebuild aggregate NIFTY identity history and check every receipt against a separate SQL reader."""
import argparse
from datetime import date, datetime
from pathlib import Path

import duckdb

from audit import ENGINE, check_day, receipts, PINS
from data import nse_identities
from evidence.storage import Store, canonical, digest
from monument import coverage


def crosscheck(db, timeline):
    # The second distinct association marks a conflict once, even if that token is reused again.
    rows = db.execute("""
        WITH first_pair AS (
            SELECT token, expiry, strike, side, lot, min(receipt) AS first_seen
            FROM observed JOIN arrivals USING(session_day) GROUP BY ALL
        ), ranked AS (
            SELECT first_seen,
                   row_number() OVER (PARTITION BY token ORDER BY first_seen, expiry, strike, side, lot) a,
                   row_number() OVER (PARTITION BY expiry, strike, side, lot ORDER BY first_seen, token) b
            FROM first_pair
        ), increments AS (
            SELECT first_seen AS receipt, count(*) FILTER(a=1) ids, count(*) FILTER(a=2) reused,
                   count(*) FILTER(b=1) terms, count(*) FILTER(b=2) changed
            FROM ranked GROUP BY first_seen
        ), sizes AS (
            SELECT receipt, count(DISTINCT session_day) AS sessions,
                   count(*) FILTER(kind='IDO') AS options, count(*) FILTER(kind='IDF') AS futures
            FROM observed JOIN arrivals USING(session_day) GROUP BY receipt
        )
        SELECT receipt, sum(sessions) OVER w, sum(options) OVER w, sum(futures) OVER w,
               sum(coalesce(ids,0)) OVER w, sum(coalesce(reused,0)) OVER w,
               sum(coalesce(terms,0)) OVER w, sum(coalesce(changed,0)) OVER w
        FROM sizes LEFT JOIN increments USING(receipt)
        WINDOW w AS (ORDER BY receipt ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
        ORDER BY receipt
    """).fetchall()
    expected = [(t.through,t.sessions,t.options,t.futures,t.distinct_tokens,t.reused_tokens,
                 t.distinct_terms,t.multiple_ids) for t in timeline.points]
    if rows != expected:
        raise ValueError("Independent receipt counts disagree")


def rebuild(directory, release):
    pinned = dict(receipts(directory))
    if digest(PINS) != release.receipt_set or sorted(pinned) != [r.session for r in release.reports]:
        raise ValueError("Different report set")
    with duckdb.connect(config={"threads":"1", "memory_limit":"256MB", "autoinstall_known_extensions":"false",
                                "autoload_known_extensions":"false"}) as db:
        db.execute("SET TimeZone='UTC'")
        db.execute("""CREATE TABLE observed(token BIGINT, kind VARCHAR, expiry DATE,
                   strike DECIMAL(20,8), side VARCHAR, lot INT, volume BIGINT, session_day DATE)""")
        db.execute("CREATE TABLE arrivals(session_day DATE PRIMARY KEY, receipt TIMESTAMPTZ)")
        def load(report):
            stamp = pinned[report.session]
            if stamp["sha256"] != report.archive or datetime.fromisoformat(stamp["captured_utc"]) != report.received:
                raise ValueError("Receipt mismatch")
            raw, mapping = nse_identities.checked_map(directory, report)
            if len(raw) != stamp["size"]:
                raise ValueError("Size mismatch")
            check_day(db, raw, report)
            db.execute("INSERT INTO arrivals VALUES (?, ?)", [report.session, report.received])
            rows = db.execute("""SELECT token, expiry, strike, side, lot
                              FROM observed WHERE session_day=?""", [report.session]).fetchall()
            if len(rows) != len(mapping) or any(
                mapping.get(token) != (str(expiry), format(strike.normalize(), "f") if strike else "", side or "", lot)
                for token, expiry, strike, side, lot in rows
            ):
                raise ValueError("Independent token mapping differs")
            return mapping
        timeline = nse_identities.build(release, load)
        crosscheck(db, timeline)
        return timeline


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Local archive with the original receipt files")
    parser.add_argument("--root", type=Path, help="Isolated verification directory for a rebuild")
    parser.add_argument("--output", type=Path, help="Create a new aggregate release")
    parser.add_argument("--session", type=date.fromisoformat)
    parser.add_argument("--token", type=int, help="Numeric report instrument ID")
    parser.add_argument("--cutoff", type=datetime.fromisoformat)
    args = parser.parse_args()
    release = coverage.load()
    if any(x is not None for x in (args.session, args.token, args.cutoff)):
        if not (args.session and args.token and args.cutoff) or args.output or args.root:
            parser.error("Supply only --session, --token and --cutoff for a local lookup")
        try:
            item = nse_identities.resolve(args.directory, release, args.session, args.token, args.cutoff)
        except LookupError:
            parser.exit(3, "No reported mapping visible at this session and cutoff.\n")
        except (ValueError, OSError):
            parser.error("Invalid lookup, missing file or integrity failure")
        print(canonical(dict(terms=item.terms_id(), version=item.version_id(), **item.model_dump(mode="json"))))
        return
    if not args.root:
        parser.error("A rebuild requires --root")
    timeline = rebuild(args.directory, release)
    body = timeline.model_dump(mode="json")
    raw = canonical(body).encode()
    if args.output:
        with args.output.open("xb") as output:
            output.write(raw)
    elif (ENGINE / "monument/nifty-receipts-v1.json").read_bytes() != raw:
        raise ValueError("Aggregate release changed")
    key = Store(args.root / "evidence").put("monument_nse_receipts_v1", body)
    print(canonical(dict(id=key, sha256=digest(raw), last=body["points"][-1], reader=body["reader"])))


if __name__ == "__main__":
    main()
