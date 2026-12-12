"""Cross-check the two changes between the formation roster and the later NSE audit."""
import csv
import argparse
from datetime import date
import json
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

from capture import PdfReader, capture, exchange, stored_bytes


HERE = Path(__file__).resolve().parent
STORE = HERE.parents[2] / ".data" / "nse-identity"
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


def verify_receipts(receipts, pinned):
    """Acquisition metadata can change. Exchange bytes and source allowlist cannot."""
    if set(receipts) != set(SOURCES) or set(pinned) != set(SOURCES):
        raise ValueError("Identity source inventory differs")
    for key, row in receipts.items():
        if (row["url"] not in SOURCES[key] or pinned[key]["url"] not in SOURCES[key]
                or any(row[field] != pinned[key][field] for field in ("size", "sha256"))):
            raise ValueError(f"Identity source differs for {key}")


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
    args = parser.parse_args()
    if args.capture:
        capture(args.store, SOURCES, "receipts.json")
    pinned = json.loads((HERE / "identity.json").read_bytes())
    receipts = json.loads((args.store / "receipts.json").read_bytes())
    verify_receipts(receipts, pinned["sources"])
    result = audit(receipts, args.store)
    if {**pinned, "sources": receipts} != result:
        raise ValueError("Identity audit differs from published record")
    print("Verified two changes against four circulars and five dated EQ files.")
