"""Reconcile all pinned NIFTY reports with an independent DuckDB aggregation."""
import argparse
from collections import defaultdict
from datetime import date, datetime
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import duckdb

ENGINE = Path(__file__).resolve().parents[3] / "apps/engine"
sys.path.insert(0, str(ENGINE))
from data import nse_fo
from data.nse_fo import Coverage, read_report, report_name
from evidence.storage import Store, canonical, digest

# Original local receipt bytes. Never fetch a rotated report or promote acquisition to exchange time.
PINS = {
    "auction-receipts.json": "330d7dbc51756da1dee6ff9d99c8c1354e9d2162b8f0a8a77da7d4372e86baa6",
    "daily-receipts.json": "5b2cf35a7a421559d7797306d6bbafabdaba1f31f75de2a0bf79159017ae5c5f",
    "extension-2026-12-11.json": "444d7799a2bad2d9a3e2a0496f248232ce66eaea9d30dc9b649695ee39c0b3e8",
}


def receipts(directory):
    found = {}
    for filename, sha in PINS.items():
        raw = (directory / filename).read_bytes()
        if digest(raw) != sha:
            raise ValueError("Pinned receipt set changed")
        for name, receipt in json.loads(raw).items():
            if name.startswith("derivatives-"):
                day = date.fromisoformat(name.removeprefix("derivatives-"))
                if day in found or receipt["url"] != "https://archives.nseindia.com/content/fo/" + report_name(day) + ".zip":
                    raise ValueError("Duplicate or unexpected report URL")
                found[day] = receipt
    if len(found) != 91:
        raise ValueError("Missing report")
    return sorted(found.items())


def check_day(db, raw, report):
    # Independent CSV reader, row selection and grouping. Only the checked member is staged.
    with TemporaryDirectory(prefix="fes-fo-") as folder:
        file = Path(folder) / "report.csv"
        with ZipFile(BytesIO(raw)) as archive:
            file.write_bytes(archive.read(report_name(report.session)))
        db.execute("""INSERT INTO observed SELECT FinInstrmId, FinInstrmTp, FininstrmActlXpryDt,
                   StrkPric, OptnTp, NewBrdLotQty, TtlTradgVol, TradDt
                   FROM read_csv(?, header=true, all_varchar=true, delim=',')
                   WHERE TckrSymb = 'NIFTY'""", [str(file)])
    rows = db.execute("""SELECT expiry, count(*) FILTER (side='CE'), count(*) FILTER (side='PE'),
                       count(*)-count(DISTINCT strike), 2*count(DISTINCT strike)-count(*),
                       count(*) FILTER (volume=0) FROM observed WHERE kind='IDO' AND session_day=?
                       GROUP BY expiry ORDER BY expiry""", [report.session]).fetchall()
    futures = db.execute("""SELECT expiry FROM observed WHERE kind='IDF' AND session_day=?
                          ORDER BY expiry""", [report.session]).fetchall()
    if (rows != [(e.expiry, e.calls, e.puts, e.pairs, e.one_sided, e.zero_volume) for e in report.expiries]
            or futures != [(d,) for d in report.futures]):
        raise ValueError(f"Independent report mismatch on {report.session}")


def build(directory):
    reports, versions = [], defaultdict(set)
    with duckdb.connect(config={"threads": "1", "memory_limit": "192MB",
                                "autoinstall_known_extensions": "false",
                                "autoload_known_extensions": "false"}) as db:
        db.execute("""CREATE TABLE observed(token BIGINT, kind VARCHAR, expiry DATE,
                   strike DECIMAL(20,8), side VARCHAR, lot INT, volume BIGINT, session_day DATE)""")
        for day, receipt in receipts(directory):
            raw = (directory / receipt["sha256"]).read_bytes()
            if len(raw) != receipt["size"] or digest(raw) != receipt["sha256"]:
                raise ValueError(f"Changed bytes on {day}")
            item, tokens = read_report(raw, day, datetime.fromisoformat(receipt["captured_utc"]))
            check_day(db, raw, item)
            for key, terms in tokens.items():
                versions[key].add(terms)
            reports.append(item)
        distinct, reused = db.execute("""SELECT count(*), count(*) FILTER (n>1) FROM
            (SELECT token, count(DISTINCT (expiry, strike, side, lot)) n FROM observed GROUP BY token)""").fetchone()
        if (distinct, reused) != (len(versions), sum(len(v) > 1 for v in versions.values())):
            raise ValueError("Independent token history mismatch")
    expiries = [e for r in reports for e in r.expiries]
    return Coverage(parser_sha256=digest(Path(nse_fo.__file__).read_bytes()), receipt_set=digest(PINS),
                    reports=tuple(reports), distinct_tokens=distinct, reused_tokens=reused,
                    options=sum(e.calls + e.puts for e in expiries), futures=sum(len(r.futures) for r in reports),
                    one_sided=sum(e.one_sided for e in expiries), zero_volume=sum(e.zero_volume for e in expiries))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, help="New file for a separately reviewed release")
    parser.add_argument("--root", type=Path, required=True, help="Isolated verification profile")
    args = parser.parse_args()
    report = build(args.directory)
    body = report.model_dump(mode="json")
    encoded = canonical(body).encode()
    if args.output:
        with args.output.open("xb") as stream:
            stream.write(encoded)
    elif (ENGINE / "monument/nifty-reports-v1.json").read_bytes() != encoded:
        raise ValueError("Pinned report differs")
    key = Store(args.root / "evidence").put("nse_fo_audit_v1", body)
    print(canonical(dict(id=key, sha256=digest(encoded), sessions=len(report.reports),
                         **report.model_dump(exclude={"reports"}))))


if __name__ == "__main__":
    main()
