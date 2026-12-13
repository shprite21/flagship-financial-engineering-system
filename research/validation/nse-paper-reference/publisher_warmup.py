"""Validate two independent publisher scopes and prepare the dated terminal inspection record."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
from io import BytesIO
from zipfile import ZipFile

from pypdf import PdfReader

from capture import EXTENDED_SESSION, LAST_SESSION, calendar, daily_sources, exchange, capture, stored_bytes
from run import read_rows, trading_hours
from identity_windows import STORE, build_windows
from replay import press_panel
from warmup import HERE, extend, inputs, require, utc, verify_receipts
from data.nse_bhavcopy import verify_paper_baseline
from evidence.storage import atomic_json


def check_scope(directory, scope, bars, dates, cutoff):
    window = build_windows(STORE, cutoff, portfolio=scope, recent=directory,
                           extend=True, warmup=True)[str(EXTENDED_SESSION)]
    key = window["baseline_sha256"]
    instruments = window["ending_identifiers"]
    selected = [b for b in bars if b.symbol in instruments]
    require(len(selected)*5 == window["raw_fields_read"], "Unexpected number of fields")

    def verify(ids=instruments, days=dates, at=cutoff):
        verify_paper_baseline(directory, key, ids, days, selected, at=at)

    def reject(message, **kwargs):
        try:
            verify(**kwargs)
        except ValueError as exc:
            if message not in str(exc):
                raise
        else:
            raise ValueError("Publisher accepted an invalid input: " + message)

    verify()
    reject("completed exchange sessions differ", days=dates[:2] + dates[3:])
    symbol = selected[0].symbol
    reject("ending identifier differs", ids={**instruments, symbol: "IN0000000000"})
    manifest = json.loads((directory / key).read_bytes())
    # Recreate only the manifest and notices, leaving the real cash archive untouched.
    with tempfile.TemporaryDirectory() as tmp:
        isolated = Path(tmp)
        (isolated / key).write_bytes((directory / key).read_bytes())
        for name, receipt in manifest["audit"]["sources"].items():
            if name not in manifest["reports"]:
                checksum = receipt["sha256"]
                (isolated / checksum).write_bytes((directory / checksum).read_bytes())
        try:
            verify_paper_baseline(isolated, key, instruments, dates, selected, at=cutoff)
        except FileNotFoundError as exc:
            require(Path(exc.filename).name == manifest["reports"][dates[0]], "Unexpected missing input")
        else:
            raise ValueError("Publisher accepted an absent cash file")
    last = max(utc(manifest["audit"]["sources"][d]["captured_utc"]) for d in dates)
    reject("report unavailable", at=last - timedelta(microseconds=1))
    bar = selected[0]
    original = bar.close
    try:
        bar.close = round(original + .01, 2)
        reject(f"ClsPric disagrees with FYERS for {symbol} on {bar.session}")
    finally:
        bar.close = original
    return dict(baseline_sha256=key, instruments=len(instruments), matched_fields=len(selected)*5,
                rejected=["missing_session", "missing_report", "changed_isin", "late_receipt", "one_paise_revision"])


def check_auction(directory, early, instruments, acquire):
    routes = {k:v for k,v in daily_sources(early).items() if k.startswith("derivatives-2026-08")}
    routes["CMTR73362"] = exchange("content/circulars/CMTR73362.pdf")
    circular = {"CMTR74466": exchange("content/circulars/CMTR74466.zip")}
    receipts = {}
    for sources, name in ((routes, "auction-receipts.json"), (circular, "auction-zip.json")):
        receipts.update(capture(directory, sources, name) if acquire else json.loads((directory/name).read_bytes()))
    verify_receipts(receipts, json.loads((HERE/"auction-receipts.json").read_bytes()))
    sop = stored_bytes(directory, "CMTR73362", receipts["CMTR73362"], routes)
    raw = stored_bytes(directory, "CMTR74466", receipts["CMTR74466"], circular)
    with ZipFile(BytesIO(raw)) as archive:
        rule = archive.read("CMTR74466.pdf")
    for pdf, terms in [(sop, ["derivative contracts are available"]),
                       (rule, ["effective from August 03, 2026", "3:15 pm to 3:35 pm"])]:
        text = " ".join(" ".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages).split())
        require(all(term in text for term in terms), "Auction rule needs review")
    stocks = set(instruments) - {"NIFTYBEES.NS"}
    for row in early:
        day = row["date"]
        if day.month != 8:
            continue
        key = f"derivatives-{day}"
        raw = stored_bytes(directory, key, receipts[key], routes)
        found = set()
        for contract in read_rows(raw, f"BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv"):
            symbol = contract["TckrSymb"] + ".NS"
            if symbol in instruments and contract["FinInstrmTp"] == "STF":
                require((contract["TradDt"],contract["Src"],contract["Sgmt"]) ==
                        (str(day),"NSE","FO"), "Unexpected futures identity")
                found.add(symbol)
        require(found == stocks, f"Review auction eligibility on {day}")
    return receipts["CMTR74466"]["url"]


def publish(directory, acquire=False):
    early, routes, receipts = inputs(directory, False)
    with tempfile.TemporaryDirectory() as work:
        record, _, _ = extend(directory, Path(work), early, routes, receipts)
    receipts.update(record["source_receipts"])
    rule = check_auction(directory, early, record["instruments"], acquire)
    routes.update(daily_sources(calendar(directory, receipts), EXTENDED_SESSION))
    bars, dates = press_panel(directory, receipts, routes, record["instruments"])
    rows = record["calendar"][:len(dates)]
    require(dates == [r["date"] for r in rows] and len(dates) == 135, "Unexpected session sequence")
    cutoff = datetime.now(timezone.utc)
    scopes = {s: check_scope(directory, s, bars, dates, cutoff) for s in ("stocks", "etf")}
    sessions = []
    for row in rows:
        day = row["date"]
        cash = receipts["exchange_close" if day == str(LAST_SESSION) else "close-" + day]
        press = receipts["press-" + day]
        opened, closed = trading_hours(day)
        sessions.append(dict(date=day, number=row["number"], settlement=row["settlement"],
                             open_ist=opened, stock_close_ist=closed, etf_close_ist="15:30",
                             schedule_url=receipts[row["source"]]["url"],
                             cash_received=cash["captured_utc"], press_received=press["captured_utc"]))
    return dict(scopes=scopes, sessions=sessions[::-1], auction_rule=rule, authenticated_fyers_observations=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--capture-auction", action="store_true")
    args = parser.parse_args()
    result = publish(args.directory, args.capture_auction)
    if args.output:
        atomic_json(args.output, result)
    else:
        require(result == json.loads((HERE / "publisher-warmup.json").read_bytes()), "Publisher audit changed")
    print(json.dumps(result["scopes"], indent=2))
