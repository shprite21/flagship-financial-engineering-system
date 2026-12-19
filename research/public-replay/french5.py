"""Acquire and inspect the public French five-industry daily research ZIP."""
import argparse
import csv
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import re
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile

URL = ("https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
       "5_Industry_Portfolios_daily_CSV.zip")
PIN = "5c06d24b3212e57f38428a2abf2869fcf61f674026b76faeba5f3c8ac8c3afa9"
ARCHIVE = "5_Industry_Portfolios_daily_CSV.zip"
MEMBER = "5_Industry_Portfolios_Daily.csv"
TABLE = "Average Value Weighted Returns -- Daily"
COLUMNS = ("Cnsmr", "Manuf", "HiTec", "Hlth", "Other")
MAX_ARCHIVE = 8 * 1024 * 1024
MAX_MEMBER = 16 * 1024 * 1024
CHECKOUT = Path(__file__).resolve().parents[2]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def inspect_archive(raw, expected=PIN):
    if not 0 < len(raw) <= MAX_ARCHIVE:
        raise ValueError("archive size outside the supported bound")
    digest = sha256(raw).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError(f"archive digest changed: got {digest}; expected {expected}")
    with ZipFile(BytesIO(raw)) as bundle:
        entries = bundle.infolist()
        if len(entries) != 1 or entries[0].filename != MEMBER:
            raise ValueError("unexpected archive layout")
        if not 0 < entries[0].file_size <= MAX_MEMBER:
            raise ValueError("unexpected archive member size")
        with bundle.open(entries[0]) as member:
            body = member.read(MAX_MEMBER + 1)
    if not 0 < len(body) <= MAX_MEMBER:
        raise ValueError("unexpected expanded size")
    reader = csv.reader(StringIO(body.decode("utf-8-sig")))
    vintage = None
    for record in reader:
        if len(record) == 1:
            label = record[0].strip()
            match = re.fullmatch(
                r"This file was created using the (\d{6}) CRSP database\.", label)
            if match:
                vintage = match[1]
            if label == TABLE:
                break
    else:
        raise ValueError("daily value-weighted table not found")
    if vintage is None or tuple(x.strip() for x in next(reader, [])) != ("", *COLUMNS):
        raise ValueError("unexpected source vintage or columns")
    start = end = None
    rows = missing_cells = 0
    for record in reader:
        if not record or all(not cell.strip() for cell in record):
            break
        if len(record) != len(COLUMNS) + 1 or not re.fullmatch(r"[0-9]{8}", record[0].strip()):
            raise ValueError("bad date or row width in daily table")
        key = record[0].strip()
        session = date.fromisoformat(f"{key[:4]}-{key[4:6]}-{key[6:]}")
        if end is not None and session <= end:
            raise ValueError("daily dates must increase strictly")
        start = start or session
        end = session
        for cell in record[1:]:
            if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", cell.strip()):
                raise ValueError("bad return in daily table")
            value = Decimal(cell.strip())
            if value in (Decimal("-99.99"), Decimal("-999")):
                missing_cells += 1
            elif value < -100:
                raise ValueError("invalid return in daily table")
        rows += 1
    if not rows:
        raise ValueError("empty daily table")
    return {
        "kind": "french-five-industry-daily-v1", "source": URL,
        "source_archive_sha256": digest, "archive_bytes": len(raw),
        "crsp_vintage": vintage, "first_session": start.isoformat(),
        "last_session": end.isoformat(), "series": list(COLUMNS),
        "rows": rows, "missing_cells": missing_cells, "native_units": "percent",
        "classification": "retrospective_public_proxy_not_executable",
    }


def bounded_file(path):
    with path.open("rb") as stream:
        return stream.read(MAX_ARCHIVE + 1)


def download():
    request = Request(URL, headers={"User-Agent": "FES public-research-replay/1.0"})
    with build_opener(NoRedirect()).open(request, timeout=30) as response:
        if response.geturl() != URL or response.status != 200:
            raise ValueError("unexpected source or HTTP status")
        return response.read(MAX_ARCHIVE + 1)


def body_for(record):
    return (json.dumps(record, sort_keys=True, indent=2) + "\n").encode("utf-8")


def save(raw, metadata, out):
    # Do not put raw source bytes in the project or overwrite a reviewed vintage.
    out = out.resolve()
    if out.is_relative_to(CHECKOUT):
        raise ValueError("choose an output folder outside the repository")
    out.mkdir(parents=True, exist_ok=True)
    vintage = out / metadata["source_archive_sha256"]
    vintage.mkdir(exist_ok=False)
    archive = vintage / ARCHIVE
    receipt = vintage / "receipt.json"
    try:
        with archive.open("xb") as stream:
            stream.write(raw)
        with receipt.open("xb") as stream:
            stream.write(body_for(metadata))
    except OSError:
        for path in (archive, receipt):
            path.unlink(missing_ok=True)
        vintage.rmdir()
        raise
    return archive, receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch")
    fetch.add_argument("--out", required=True, type=Path)
    local = commands.add_parser("inspect")
    local.add_argument("archive", type=Path)
    for command in (fetch, local):
        scope = command.add_mutually_exclusive_group()
        scope.add_argument("--sha256", default=PIN,
                           help="expected exact ZIP hash (defaults to the reviewed archive)")
        scope.add_argument("--allow-new-vintage", action="store_true",
                           help="inspect an unpinned revision; never implies prior replay")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{64}", args.sha256):
        parser.error("--sha256 must be 64 lower-case hexadecimal characters")
    try:
        if args.command == "fetch":
            if args.out.resolve().is_relative_to(CHECKOUT):
                raise ValueError("choose an output folder outside the repository")
            raw = download()
            received = datetime.now(timezone.utc)
        else:
            raw = bounded_file(args.archive)
        metadata = inspect_archive(raw, None if args.allow_new_vintage else args.sha256)
        if args.command == "fetch":
            metadata["local_receipt_utc"] = received.isoformat()
            archive, receipt = save(raw, metadata, args.out)
            metadata = metadata | {"archive": str(archive), "receipt": str(receipt)}
        print(json.dumps(metadata, sort_keys=True))
    except (ValueError, OSError, URLError, BadZipFile, InvalidOperation, csv.Error) as exc:
        parser.exit(2, f"Public replay input unavailable: {exc}\n")


if __name__ == "__main__":
    main()
