"""Reconstruct a Nifty 50 change from dated documents and check four withheld rosters."""
import argparse
import csv
from datetime import datetime
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile

from pypdf import PdfReader

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "apps/engine"))

from evidence.storage import Store, atomic_json, canonical, digest
from qresearch.membership import MembershipAuditConfig, MembershipBook
from qresearch.service import run


def load_source(archive, item, fetch):
    path = archive / item["file"]
    if not path.exists() and fetch:
        import requests
        response = requests.get(item["url"], timeout=(5, 30))
        response.raise_for_status()
        raw = response.content
        if sha256(raw).hexdigest() != item["sha256"]:
            raise ValueError(f"Online file changed: {item['url']}")
        archive.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != item["sha256"]:
        raise ValueError(f"Archive checksum differs: {path.name}")
    return raw


def roster(raw, date):
    reader = PdfReader(BytesIO(raw))
    text = " ".join(page.extract_text() for page in reader.pages)
    if "Nifty Index Constituent as on " + date not in " ".join(text.split()):
        raise ValueError("Roster date or title differs")
    identifiers = re.findall(r"\bIN[A-Z0-9]{9}[0-9]\b", text)
    if len(identifiers) != 50 or len(set(identifiers)) != 50:
        raise ValueError("Expected one occurrence of each of fifty ISINs")
    return set(identifiers)


def equity_symbols(raw):
    with ZipFile(BytesIO(raw)) as archive:
        rows = csv.DictReader(StringIO(archive.read("cm15DEC2020bhav.csv").decode("ascii")))
        mapping = {}
        for row in rows:
            if row["SERIES"] != "EQ":
                continue
            if row["TIMESTAMP"] != "15-DEC-2020" or row["ISIN"] in mapping:
                raise ValueError("Ambiguous or misdated exchange symbol mapping")
            mapping[row["ISIN"]] = row["SYMBOL"]
    return mapping


def protocol(opening, symbols, notice, references):
    text = " ".join(PdfReader(BytesIO(notice)).pages[0].extract_text().split())
    if "February 23, 2021" not in text or "from March 31, 2021 (close of March 30, 2021)" not in text:
        raise ValueError("Unexpected notice or implementation date")
    section = text.split("1) NIFTY 50", 1)[1].split("2) NIFTY Next 50", 1)[0]
    excluded, included = section.split("The following company is being included:", 1)
    if ("being excluded:" not in excluded or "GAIL (India) Ltd. GAIL" not in excluded
            or "Tata Consumer Products Ltd. TATACONSUM" not in included):
        raise ValueError("Replacement does not match the Nifty 50 notice")
    changed = {isin: sym for isin, sym in symbols.items() if sym in {"GAIL", "TATACONSUM"}}
    if set(changed.values()) != {"GAIL", "TATACONSUM"} or len(changed) != 2:
        raise ValueError("Changed symbols have ambiguous exchange identities")
    added = next(isin for isin, sym in changed.items() if sym == "TATACONSUM")
    removed = next(isin for isin, sym in changed.items() if sym == "GAIL")
    if removed not in opening or added in opening:
        raise ValueError("Change conflicts with the opening roster")

    # This retrospective availability convention is documented separately from receipt in 2026.
    # The December 15 roster PDF was created December 16 at 08:49 IST.
    events = [dict(event_id="opening-" + isin, instrument_id=isin, symbol=symbols[isin],
                   effective_at="2020-12-15T10:00:00Z", available_at="2020-12-16T18:30:00Z",
                   state="member", source=references["opening"]["url"] + "#" + references["opening"]["sha256"])
              for isin in sorted(opening)]
    for isin, state in [(removed, "removed"), (added, "member")]:
        events.append(dict(event_id="2021-03-31-" + isin, instrument_id=isin, symbol=symbols[isin],
                           effective_at="2021-03-31T03:45:00Z", available_at="2021-02-23T18:30:00Z",
                           state=state, source=references["replacement"]["url"] + "#" + references["replacement"]["sha256"]))
    return MembershipAuditConfig(universe_name="Nifty 50 · March 2021 reconstitution",
        source_coverage="Dated cash-equity rosters and a published review, reconstructed retrospectively. "
                        "Availability cutoffs are modeled. No delisting returns or complete corporate-action history.",
        instrument_ids=sorted(opening | {added}), events=events,
        formation_times=["2021-02-23T10:00:00Z", "2021-02-24T03:45:00Z", "2021-03-30T10:00:00Z",
                         "2021-03-31T03:44:59Z", "2021-03-31T03:45:00Z", "2021-03-31T10:00:00Z",
                         "2021-04-01T10:00:00Z", "2021-06-30T10:00:00Z"]), added, removed


def independent_checks(result, config, added, removed, withheld):
    ledger = result["results"]["Security history"]["observations"]
    by_time = {}
    for row in ledger:
        selected = by_time.setdefault(row["decision_at"], set())
        if row["eligible"]:
            selected.add(row["instrument_id"])
    checkpoints = []
    for date, expected in withheld.items():
        actual = by_time[date + "T10:00:00+00:00"]
        if actual != expected:
            raise ValueError(f"Reconstructed roster differs on {date}: {sorted(actual ^ expected)}")
        checkpoints.append(dict(date=date, matching_isins=len(actual), roster_sha256=digest(sorted(expected))))
    before = by_time["2021-03-31T03:44:59+00:00"]
    after = by_time["2021-03-31T03:45:00+00:00"]
    if before-after != {removed} or after-before != {added} or any(len(ids) != 50 for ids in by_time.values()):
        raise ValueError("Incorrect membership at effective-time boundary")

    book = MembershipBook(config.events, config.instrument_ids)
    effective = datetime.fromisoformat("2021-03-31T03:45:00+00:00")
    first_known = datetime.fromisoformat("2021-02-23T18:30:00+00:00")
    earlier = datetime.fromisoformat("2021-02-23T18:29:59+00:00")
    states = []
    for cutoff in (earlier, first_known):
        snapshot = book.snapshot(effective, cutoff)
        states.append((snapshot[removed].state, snapshot[added].state if snapshot[added] else "unknown"))
    if states != [("member", "unknown"), ("removed", "member")]:
        raise ValueError("Change leaked before the announcement availability cutoff")
    return checkpoints


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ROOT/".data/flagship/reference-inputs/nifty-membership-2021")
    parser.add_argument("--store", type=Path, default=ROOT/".data/flagship/evidence")
    parser.add_argument("--output", type=Path, help="Export directory; defaults to a directory named for the result ID")
    parser.add_argument("--fetch", action="store_true", help="Download only missing, pinned documents")
    args = parser.parse_args()
    sources = json.loads((HERE/"sources.json").read_bytes())
    raw = {name: load_source(args.archive, item, args.fetch) for name, item in sources.items()}
    config, added, removed = protocol(roster(raw["opening"], "15.12.2020"), equity_symbols(raw["symbols"]),
                                      raw["replacement"], sources)
    # The four evaluation files do not participate in the initial set, event list or security mapping.
    dates = {"check_before":"2021-03-30", "check_after":"2021-03-31", "after_april":"2021-04-01", "june":"2021-06-30"}
    withheld = {date: roster(raw[key], datetime.fromisoformat(date).strftime("%d.%m.%Y")) for key,date in dates.items()}
    db = Store(args.store)
    key = run(db, "membership-audit", config, lambda: False, lambda *_: None)
    result = db.get(key, "quant_result")
    checks = independent_checks(result, config, added, removed, withheld)
    # Code and dependency fingerprints identify the particular build. Keep the original run
    # pinned while comparing the complete configuration, inputs, limits and results across builds.
    evidence = {k: v for k, v in result.items() if k not in {"code", "source_files"}}
    summary = dict(result_id=key, evidence_sha256=digest(evidence), code_sha256=digest(result["code"]),
                   roster_checks=checks, formation_count=len(config.formation_times),
                   source_manifest_sha256=digest((HERE/"sources.json").read_bytes()),
                   added_isin=added, removed_isin=removed,
                   engine_classification=result["results"]["Formation coverage"]["metrics"]["classification"])
    reference = json.loads((HERE/"result.json").read_bytes())
    comparable = reference.keys() - {"code_sha256", "result_id"}
    if any(summary[k] != reference[k] for k in comparable):
        raise ValueError("Frozen membership inputs, results or independent checks differ")
    if summary["code_sha256"] == reference["code_sha256"] and key != reference["result_id"]:
        raise ValueError("Result identity differs under the original code fingerprint")
    output = args.output or ROOT/"outputs/verification/nifty-membership"/key
    output.mkdir(parents=True, exist_ok=True)
    (output/"complete.json").write_text(canonical(result), encoding="utf-8")
    atomic_json(output/"checks.json", summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
