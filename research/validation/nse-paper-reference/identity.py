"""Cross-check the two changes between the formation roster and the later NSE audit."""
import csv
import argparse
from datetime import date, datetime, timedelta
import sys
import json
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

from capture import PdfReader, capture, exchange, stored_bytes


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "apps/engine"))
from data.nse_identity import IdentityBook, IST
STORE = HERE.parents[2] / ".data" / "nse-identity"
ISSUERS = {symbol: ("https://cms-assets.bajajfinserv.in/is/content/bajajfinance/" + path + "?fmt=pdf&scl=1",)
           for symbol, path in (("BAJAJFINSV", "bfs-q3-2022-23-financialspdf"),
                                ("BAJFINANCE", "q1-bfs-press-release-2025-26pdf"))}
SOURCES = {name: exchange(f"content/circulars/{name}.pdf") for name in
           ("CML53597", "FAOP53548", "CML68472", "FAOP68547")}
for day in ("12", "13", "14"):
    SOURCES[f"2022-09-{day}"] = exchange(f"content/historical/EQUITIES/2022/SEP/cm{day}SEP2022bhav.csv.zip")
for day in ("13", "16"):
    SOURCES[f"2025-06-{day}"] = exchange(f"content/cm/BhavCopy_NSE_CM_0_0_0_202506{day}_F_0000.csv.zip")


def observed(raw, day, symbol):
    with ZipFile(BytesIO(raw)) as archive:
        name, = archive.namelist()
        rows = csv.DictReader(StringIO(archive.read(name).decode("utf-8-sig")))
        match, = [r for r in rows if r.get("SYMBOL", r.get("TckrSymb")) == symbol
                  and r.get("SERIES", r.get("SctySrs")) == "EQ"]
    expected = day[8:] + "-SEP-2022" if day.startswith("2022") else day
    if match.get("TIMESTAMP", match.get("TradDt")) != expected:
        raise ValueError("Unexpected trading date")
    return match["ISIN"]


def verify_receipts(receipts, pinned, sources=SOURCES):
    """Acquisition metadata can change. Exchange bytes and source allowlist cannot."""
    if set(receipts) != set(sources) or set(pinned) != set(sources):
        raise ValueError("Identity source inventory differs")
    for key, row in receipts.items():
        if (row["url"] not in sources[key] or pinned[key]["url"] not in sources[key]
                or any(row[field] != pinned[key][field] for field in ("size", "sha256"))):
            raise ValueError(f"Identity source differs for {key}")


def bonus_evidence(store, receipts):
    pages = {}
    for symbol in ISSUERS:
        raw = stored_bytes(store, symbol, receipts[symbol], ISSUERS)
        pages[symbol] = [" ".join(p.extract_text().split()) for p in PdfReader(BytesIO(raw)).pages]
    notes = pages["BAJAJFINSV"][1]
    if ("30 January 2023" not in notes or "On 15 September 2022, the Allotment Committee allotted 796,407,730" not in notes
            or "National Stock Exchange of India Limited w.e.f. 22 September 2022" not in notes):
        raise ValueError("Finserv allotment or listing evidence missing")
    if ("25 July 2025" not in pages["BAJFINANCE"][3] or
            "BFL issued 4 fully paid bonus equity shares for every 1 fully paid equity share on 17 June 2025" not in pages["BAJFINANCE"][1]):
        raise ValueError("Finance issue evidence missing")
    return {
        "BAJAJFINSV": dict(disclosure="2023-01-30", allotment="2022-09-15", listing="2022-09-22"),
        "BAJFINANCE": dict(disclosure="2025-07-25", issuance="2025-06-17", listing=None),
    }


def as_of_bonus(event, cutoff):
    """Date-only reports become eligible the following day. Never infer account availability."""
    visible = date.fromisoformat(event["disclosure"]) < cutoff
    return dict(facts=event.copy() if visible else {}, account_credit=None, sellable_from=None)


def disclosure_views(events, reports):
    views = {}
    for event in events:
        report = reports[event["symbol"]]
        published = date.fromisoformat(report["disclosure"])
        days = [date.fromisoformat(event["trade_ex_date"]), published, published + timedelta(days=1)]
        views[event["symbol"]] = [dict(cutoff=str(day), **as_of_bonus(report, day)) for day in days]
    return views


def identity_views(pinned):
    formation = json.loads((HERE.parent / "nse-momentum/protocol.json").read_bytes())["selection_isins_as_of_formation"]
    changes = json.loads((HERE / "result.json").read_bytes())["changed_since_formation"]
    book = IdentityBook.from_audit(pinned, formation, changes)
    captured = max(datetime.fromisoformat(r["captured_utc"]) for r in pinned["sources"].values())
    views = {}
    for event in pinned["events"]:
        symbol = event["symbol"]
        views[symbol] = []
        for label, historical, use_capture in (
            ("Session date · reconstructed", True, False),
            ("Session date · local receipts", False, False),
            ("After archive capture · local receipts", False, True),
        ):
            rows = []
            for check in event["checks"]:
                day = date.fromisoformat(check["session"])
                at = captured if use_capture else datetime.combine(day, datetime.min.time(), IST)
                rows.append(dict(cutoff=at.isoformat(), **book.resolve(symbol, day, at, reconstruction=historical)))
            views[symbol].append(dict(label=label, rows=rows))
    return views


def audit(receipts, store=STORE):
    data = {k: stored_bytes(store, k, receipts[k], SOURCES) for k in SOURCES}
    formation = json.loads((HERE.parent / "nse-momentum/protocol.json").read_bytes())["selection_isins_as_of_formation"]
    changes = json.loads((HERE / "result.json").read_bytes())["changed_since_formation"]
    events = []
    for symbol, listing, adjustment, published, effective, switch, split, bonus, ratio in (
        ("BAJAJFINSV", "CML53597", "FAOP53548", "2022-09-08", "2022-09-13", "2022-09-14",
         5, 1, "Stock split ratio : 5:1 Bonus issue ratio : 1:1 Ex-Date : September 13, 2022"),
        ("BAJFINANCE", "CML68472", "FAOP68547", "2025-06-11", "2025-06-16", "2025-06-16",
         2, 4, "Split (2:1) and Bonus (4:1) Ex date & effective date 16-Jun-2025"),
    ):
        key = symbol + ".NS"
        old, new = formation[key], changes[key]["current"]
        notice, factor = [" ".join(PdfReader(BytesIO(data[k])).pages[0].extract_text().split())
                          for k in (listing, adjustment)]
        def label(day):
            return date.fromisoformat(day).strftime("%B %d, %Y")
        if (changes[key]["formation"] != old or old == new or symbol not in notice or new not in notice
                or "Date: " + label(published) not in notice or "w.e.f. " + label(switch) not in notice
                or "i.e., " + label(effective) not in notice or symbol not in factor or ratio not in factor):
            raise ValueError(f"Unconfirmed corporate action for {symbol}")
        checks = []
        for day in sorted(k for k in data if k.startswith(effective[:7])):
            isin = observed(data[day], day, symbol)
            if isin != (new if day >= switch else old):
                raise ValueError(f"Unexpected reported ISIN for {symbol} on {day}")
            trade = new if day >= effective else old
            checks.append(dict(session=day, reported_isin=isin, trade_isin=trade, discrepancy=trade != isin))
        events.append(dict(symbol=symbol, listing=listing, adjustment=adjustment, listing_date=published,
                           trade_ex_date=effective, first_new_file_date=switch, split_multiple=split,
                           bonus_per_post_split_share=bonus, combined_multiple=split*(1+bonus), checks=checks))
    return dict(events=events, sources=receipts, scope="Historical identity checks only. Publication dates have no intraday precision. No credit or tradability date inferred.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--store", type=Path, default=STORE)
    parser.add_argument("--export-views", type=Path)
    parser.add_argument("--export-identities", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.store, SOURCES, "receipts.json")
        capture(args.store, ISSUERS, "issuers.json")
    pinned = json.loads((HERE / "identity.json").read_bytes())
    receipts = json.loads((args.store / "receipts.json").read_bytes())
    verify_receipts(receipts, pinned["sources"])
    result = audit(receipts, args.store)
    if {**pinned, "sources": receipts} != result:
        raise ValueError("Identity audit differs from published record")
    identities = identity_views(pinned)
    if args.export_identities:
        with args.export_identities.open("x", encoding="utf-8", newline="\n") as output:
            json.dump(identities, output, indent=2, sort_keys=True)
            output.write("\n")
    elif identities != json.loads((HERE / "identity-views.json").read_bytes()):
        raise ValueError("Published identity views differ from the audit")
    issuer = json.loads((HERE / "bonus.json").read_bytes())
    acquired = json.loads((args.store / "issuers.json").read_bytes())
    verify_receipts(acquired, issuer["sources"], ISSUERS)
    if bonus_evidence(args.store, acquired) != issuer["events"]:
        raise ValueError("Bonus audit differs from published record")
    views = disclosure_views(result["events"], issuer["events"])
    if args.export_views:
        with args.export_views.open("x", encoding="utf-8", newline="\n") as output:
            json.dump(views, output, indent=2, sort_keys=True)
            output.write("\n")
    elif views != json.loads((HERE / "disclosure-views.json").read_bytes()):
        raise ValueError("Published disclosure views differ from the audit")
    print("Verified two retrospective bonus disclosures. Account credit is unverified.")
    print("Verified two changes against four circulars and five dated EQ files.")
