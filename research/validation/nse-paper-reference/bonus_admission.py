"""Separate replay for the corrected BAJFINANCE bonus notice and exchange admission."""
import argparse
from datetime import datetime
from io import BytesIO
import json
from pathlib import Path
import re

from capture import PdfReader, capture, exchange, stored_bytes
from identity import HERE, IST, STORE, observed, verify_receipts
from data.bonus_admission import admission_view

ARCHIVE = STORE / "bonus-2025-06-18-v1"
FILE = HERE / "bonus-admission-2025.json"
SOURCES = {code: exchange(f"content/circulars/{code}.pdf") for code in (
    "CML68455", "CML68469", "CML68472")}
SOURCES["allotment"] = exchange("corporate/BAJFINANCE_17062025163606_SEIntimation_Bonus_Allotment_June2025.pdf")
for day in ("17", "18"):
    SOURCES[f"2025-06-{day}"] = exchange(f"content/cm/BhavCopy_NSE_CM_0_0_0_202506{day}_F_0000.csv.zip")

def reconcile(pages, reports):
    """Reconcile exchange terms, issuer amounts and the two separate EQ observations."""
    old = json.loads((HERE.parent / "nse-momentum/protocol.json").read_bytes())[
        "selection_isins_as_of_formation"]["BAJFINANCE.NS"]
    new = json.loads((HERE / "result.json").read_bytes())["changed_since_formation"][
        "BAJFINANCE.NS"]["current"]
    required = {
        "CML68455": ("NSE/CML/68455 Date: June 10, 2025", "Bonus Issue of Bajaj Finance Limited",
                     "effective from June 18, 2025", "Symbol BAJFINANCE", f"ISIN {old}",
                     "Record Date 16-June-2025", "Deemed Date of Allotment 17-June-2025"),
        "CML68469": ("NSE/CML/68469 Date: June 11, 2025", "Corrigendum", "NSE/CML/68455",
                     "Bajaj Finance Limited", "NSE/CML/68472", f"new ISIN {new}"),
        "CML68472": ("NSE/CML/68472 Date: June 11, 2025", "BAJFINANCE", new,
                     "w.e.f. June 16, 2025", "Ex-date i.e., June 16, 2025"),
        "allotment": ("Bajaj Finance Limited", "allotted i.e., 17 June 2025",
                      "proportion of 4:1", "as on 16 June 2025"),
    }
    for name, clauses in required.items():
        if any(clause not in pages[name] for clause in clauses):
            raise ValueError(f"Unexpected evidence in {name}")
    def numbers(name, pattern):
        matches = re.findall(pattern, pages[name])
        if len(matches) != 1:
            raise ValueError(f"Unconfirmed security count in {name}")
        return int(matches[0].replace(",", ""))
    issued = numbers("allotment", r"allotment date\) ([\d,]+) equity shares")
    listed = numbers("CML68455", r"No. of Securities ([\d,]+)")
    first = numbers("CML68455", r"Number Range (\d+) to")
    last = numbers("CML68455", r"Number Range \d+ to (\d+)")
    if (issued != listed or issued != last - first + 1 or issued != 4 * (first - 1)
            or issued != 4_971_429_216):
        raise ValueError("Allotted units, bonus ratio or distinctive range differ")
    if reports != {"2025-06-17": new, "2025-06-18": new}:
        raise ValueError("EQ file does not confirm corrected ISIN")
    return dict(record_date="2025-06-16", allotment="2025-06-17", admission="2025-06-18",
                original_isin=old, corrected_isin=new, allotted_units=issued, reports=reports,
                published={"CML68455": "2025-06-10", "CML68469": "2025-06-11",
                           "CML68472": "2025-06-11", "allotment": "2025-06-17",
                           **{day: day for day in reports}})


def views(record):
    cutoffs = [datetime(2025, 6, day, tzinfo=IST) for day in (10, 11, 12, 16, 17, 18, 19)]
    last = max(datetime.fromisoformat(v["captured_utc"]) for v in record["sources"].values())
    return [admission_view(record, at, reconstruction=True) for at in cutoffs] + [
        admission_view(record, cutoffs[-1]), admission_view(record, last)]


def extract(directory):
    receipts = json.loads((directory / "receipts.json").read_bytes())
    if set(receipts) != set(SOURCES):
        raise ValueError("Incomplete admission source inventory")
    original = json.loads((HERE / "identity.json").read_bytes())["sources"]["CML68472"]
    if receipts["CML68472"]["sha256"] != original["sha256"]:
        raise ValueError("Previously verified ISIN notice changed")
    pages, reports = {}, {}
    for name in SOURCES:
        raw = stored_bytes(directory, name, receipts[name], SOURCES)
        if name.startswith("2025-"):
            reports[name] = observed(raw, name, "BAJFINANCE")
        else:
            pages[name] = " ".join(" ".join(p.extract_text() for p in
                                           PdfReader(BytesIO(raw)).pages).split())
    return pages, reports, receipts


def audit(directory):
    pages, reports, receipts = extract(directory)
    result = dict(**reconcile(pages, reports), sources=receipts)
    return dict(**result, views=views(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--store", type=Path, default=ARCHIVE)
    parser.add_argument("--output", type=Path, help="Fresh record, never overwrite an existing file")
    args = parser.parse_args()
    if args.capture:
        capture(args.store, SOURCES, "receipts.json")
    result = audit(args.store)
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as output:
            output.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    else:
        pinned = json.loads(FILE.read_bytes())
        verify_receipts(result["sources"], pinned["sources"], SOURCES)
        if pinned["views"] != views(pinned) or {k: v for k, v in result.items()
                if k not in {"sources", "views"}} != {k: v for k, v in pinned.items()
                if k not in {"sources", "views"}}:
            raise ValueError("Admission terms or release views differ")
    print("BAJFINANCE", result["admission"], result["corrected_isin"],
          result["allotted_units"], "shares. Credit unverified.")
