"""Archive the public primary sources for the December 7, 2026 NSE reference audit."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from io import BytesIO, StringIO
from pathlib import Path
import sqlite3

import requests
from pypdf import PdfReader


HOSTS = ("archives.nseindia.com", "nsearchives.nseindia.in", "nsearchives.nseindia.com")
LAST_SESSION = date(2026, 12, 7)
EXTENDED_SESSION = date(2026, 12, 11)
MONTHLY = ("CMPT75576", "CMPT76152", "CMPT76729", "CMPT77281")


def exchange(path):
    return tuple(f"https://{host}/{path}" for host in HOSTS)


SOURCES = {code: exchange(f"content/circulars/{code}.pdf") for code in (
    "CMPT75576", "CMPT76152", "CMPT76729", "CMPT77037", "CMPT77281", "CMTR76941", "CMTR77754")}
SOURCES.update(
    CMTR77355=exchange("content/circulars/CMTR77355.zip"),
    cas_faq=exchange("web/mediaattachment/2026-11/FAQs_for_CM_and_FO_FOR_CAS_2.0_20261109152618.pdf"),
    initial_cas_faq=exchange("web/mediaattachment/2026-10/FAQs_on_Closing_Auction_Session_CAS_in_the_CM_and_changes_in_FO_Segment_ver3_20261023220345.pdf"),
    fyers_master=("https://public.fyers.in/sym_details/NSE_CM.csv",),
    fyers_json=("https://public.fyers.in/sym_details/NSE_CM_sym_master.json",),
    asian_paints_filing=exchange("corporate/ASIANPAINT_29102026140936_OutcomeofBM29102026signed.pdf"),
    exchange_close=exchange("content/cm/BhavCopy_NSE_CM_0_0_0_20261207_F_0000.csv.zip"),
)


def stored_bytes(directory, name, receipt, sources):
    checksum = receipt["sha256"]
    if receipt["url"] not in sources[name] or len(checksum) != 64 or any(c not in "0123456789abcdef" for c in checksum):
        raise ValueError(f"Unrecognized source identity for {name}")
    raw = (directory / checksum).read_bytes()
    if len(raw) != receipt["size"] or sha256(raw).hexdigest() != checksum:
        raise ValueError(f"Checksum mismatch for {name}")
    return raw


def calendar(directory, receipts):
    return clearing_rows(directory, receipts, MONTHLY, SOURCES, 9, (2026165, 2026247))


def clearing_rows(directory, receipts, monthly, sources, start_month, bounds):
    rows = []
    for month, name in enumerate(monthly, start=start_month):
        raw = stored_bytes(directory, name, receipts[name], sources)
        annex = PdfReader(BytesIO(raw)).pages[1].extract_text(extraction_mode="layout")
        if "SETTLEMENT CALENDAR NORMAL SEGMENT (ROLLING T+1)" not in annex:
            raise ValueError(f"Unexpected clearing annexure for {name}")
        for line in annex.splitlines():
            fields = line.split()
            if fields[:1] != ["M"]:
                continue
            _, number, start, end, confirmation, settlement = fields
            day, settled = (datetime.strptime(value, "%d-%b-%y").date() for value in (start, settlement))
            if start != end or confirmation != settlement or settled <= day or day.month != month or day.year != 2026:
                raise ValueError(f"Unexpected normal settlement row {fields}")
            if rows and (int(number) != rows[-1]["number"] + 1 or day <= rows[-1]["date"]):
                raise ValueError(f"Gap or duplication in clearing sequence at {day}")
            rows.append(dict(date=day, number=int(number), settlement=settled, source=name))
    if not rows or (rows[0]["number"], rows[-1]["number"]) != bounds:
        raise ValueError("Expected the complete clearing sequence")
    return rows


def daily_sources(sessions, through=LAST_SESSION):
    sources = {}
    for session in sessions:
        day = session["date"]
        if day > through:
            break
        if day != LAST_SESSION:
            sources[f"close-{day}"] = exchange(f"content/cm/BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip")
        sources[f"derivatives-{day}"] = exchange(f"content/fo/BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip")
        sources[f"press-{day}"] = exchange(f"archives/equities/bhavcopy/pr/PR{day:%d%m%y}.zip")
    return sources


def download(name, urls):
    errors = []
    for url in urls:
        try:
            with requests.get(url, timeout=(5, 12)) as response:
                response.raise_for_status()
                raw = response.content
                if url.endswith(".pdf") and not raw.startswith(b"%PDF"):
                    raise ValueError("expected PDF")
                if url.endswith(".zip") and not raw.startswith(b"PK"):
                    raise ValueError("expected ZIP")
                if name == "fyers_master":
                    rows = csv.reader(StringIO(raw.decode("utf-8-sig")))
                    dates = [r[7] for r in rows if len(r) > 9 and r[9] == "NSE:NIFTYBEES-EQ"]
                    if dates != [str(LAST_SESSION)]:
                        raise ValueError("FYERS CSV has rotated or changed. Restore the archived December 7 master.")
                if name == "fyers_json":
                    payload = response.json()
                    if not isinstance(payload, dict) or payload.get("NSE:NIFTYBEES-EQ", {}).get("lastUpdate") != str(LAST_SESSION):
                        raise ValueError("FYERS metadata has rotated or changed. Restore the archived December 7 master.")
                receipt = dict(url=url, sha256=sha256(raw).hexdigest(), size=len(raw),
                               captured_utc=datetime.now(timezone.utc).isoformat(),
                               last_modified=response.headers.get("Last-Modified"))
                return raw, receipt
        except (requests.RequestException, ValueError) as exc:
            errors.append(f"{url}: {exc}")
    raise ValueError(" | ".join(errors))


def capture(directory, sources, filename):
    directory.mkdir(parents=True, exist_ok=True)
    receipts = directory / filename
    rows = json.loads(receipts.read_bytes()) if receipts.exists() else {}
    for name, row in rows.items():
        stored_bytes(directory, name, row, sources)
    failed = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {pool.submit(download, name, urls): name for name, urls in sources.items() if name not in rows}
        for job in as_completed(jobs):
            name = jobs[job]
            try:
                raw, receipt = job.result()
            except ValueError as exc:
                failed.append(name)
                print(name, exc, flush=True)
                continue
            target = directory / receipt["sha256"]
            staging = target.with_suffix(".part")
            staging.write_bytes(raw)
            staging.replace(target)
            rows[name] = receipt
            pending = receipts.with_suffix(".tmp")
            pending.write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            pending.replace(receipts)
            print(name, target.name, len(raw), flush=True)
    if failed:
        raise SystemExit("Incomplete capture: " + ", ".join(sorted(failed)))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--extend", action="store_true")
    args = parser.parse_args()
    directory = args.directory
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "capture.lock.sqlite", timeout=2)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        primary = capture(directory, SOURCES, "receipts.json")
        sessions = calendar(directory, primary)
        capture(directory, daily_sources(sessions), "daily-receipts.json")
        if args.extend:
            later = [s for s in sessions if s["date"] > LAST_SESSION]
            capture(directory, daily_sources(later, EXTENDED_SESSION), f"extension-{EXTENDED_SESSION}.json")
        lock.commit()
