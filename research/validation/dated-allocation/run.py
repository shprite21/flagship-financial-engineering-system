"""Freeze the scoped private panel and run the same registered action as the terminal."""
import argparse
from datetime import date, datetime, time, timedelta, timezone
import json
import os
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "apps/engine"))

from evidence.storage import Store, canonical, digest
from qresearch.dated_allocation import DatedAllocationConfig
from qresearch.history import validate_history, package
from qresearch.service import run


def freeze(folder):
    protocol = json.loads((HERE/"protocol.json").read_text())
    archive = json.loads((HERE/"sources.json").read_text())
    raw_manifest = (folder/"manifest.json").read_bytes()
    if digest(raw_manifest) != protocol["price_manifest_sha256"]:
        raise ValueError("Private market data manifest differs from the study protocol")
    manifest = json.loads(raw_manifest)
    first, last = protocol["warmup_start"], protocol["windows"][-1][1]
    assets = list(protocol["instruments"])
    ny = ZoneInfo("America/New_York")
    sessions = []
    day = date.fromisoformat(first)
    while day.isoformat() <= last:
        if day.weekday() < 5 and day.isoformat() not in protocol["closed_weekdays"]:
            sessions.append(day.isoformat())
        day += timedelta(days=1)
    rows = {s: {"date": s} for s in sessions}
    hashes = {}
    for symbol in assets:
        raw = (folder/"raw"/f"{symbol}.json").read_bytes()
        spec = next(s for s in manifest["symbols"] if s["symbol"] == symbol)
        if digest(raw) != spec["sha256"] or spec["currency"] != "USD" or spec["exchange"] != "NYQ":
            raise ValueError(f"{symbol} source identity, exchange or currency mismatch")
        hashes[symbol] = spec["sha256"]
        series = json.loads(raw)["chart"]["result"][0]
        if series["meta"]["symbol"] != symbol:
            raise ValueError("Vendor symbol mismatch")
        for kind, group in series.get("events", {}).items():
            for event in group.values():
                event_day = datetime.fromtimestamp(event["date"], ny).date().isoformat()
                if first <= event_day <= last or (kind == "splits" and event_day > last):
                    raise ValueError("Detected corporate action requires action-aware accounting")
        seen = []
        for stamp, close in zip(series["timestamp"], series["indicators"]["quote"][0]["close"], strict=True):
            label = datetime.fromtimestamp(stamp, ny).date().isoformat()
            if first <= label <= last:
                seen.append(label)
                if label in rows:
                    rows[label][symbol] = close
        if seen != sessions:
            raise ValueError(f"{symbol} coverage differs from the independent session grid")
    marks = validate_history(list(rows.values()), assets)
    clocks = [datetime.combine(date.fromisoformat(s), time(16), ny).astimezone(timezone.utc).isoformat() for s in sessions]
    limits = [protocol["study_selection"], archive["price_note"],
              "Short, adjacent retrospective windows from one sector and one pandemic episode. The intervals condition on this sample.",
              "The terminal mark retains holdings. Costs reflect modeled entry and rebalancing. Volume, spread and forced liquidation are unobserved."]
    checks = [
        dict(check="Source identity and calendar", finding=f"Verified manifest, both raw responses and all {len(sessions)} expected sessions."),
        dict(check="Corporate actions", finding="No vendor action in the panel or subsequent split in the archive. Independent action coverage is unknown."),
        dict(check="Membership", finding="Two dated security IDs and one announced index deletion within the study sleeve."),
        dict(check="Vintage leakage", finding="Each decision applies publication and effective timestamps independently."),
        dict(check="Prices and liquidity", finding="Retrospective vendor closes. Historical quote availability and executable size are unverified."),
        dict(check="Selection, multiple testing and publication", finding="Event-selected experiment. Three alternatives share a baseline. All 24 policy and cost trials are retained. External trial history is unknown.")]
    return package("Dow energy · dated payroll study · historical USD closes", marks, assets, "USD",
                   dict(kind="Dated payroll and Dow energy archive", synthetic=False, archive=archive,
                        protocol=protocol, manifest_sha256=digest(raw_manifest), raw_sha256=hashes,
                        captured_utc=manifest["retrieved_utc"], session_closes=clocks, integrity_checks=checks,
                        fixed_membership_eligible=False, decision_time_eligible=False,
                        decision_time_limits=["Vendor closes captured retrospectively"]),
                   limits)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices", type=Path, required=True, help="Directory with the private manifest and raw responses")
    parser.add_argument("--store", type=Path, default=Path(os.environ.get("Q_FLAGSHIP_DATA", ROOT/".data/flagship"))/"evidence")
    parser.add_argument("--export", type=Path, help="Private complete result for offline replay")
    parser.add_argument("--verify", action="store_true", help="Compare derived tables against the retained result")
    args = parser.parse_args()
    history = freeze(args.prices)
    db = Store(args.store)
    history_id = db.put("quant_dataset", history)
    protocol = history["source"]["protocol"]
    alpha, sizing, execution = (protocol[key] for key in ("alpha", "sizing", "execution"))
    config = DatedAllocationConfig(history_id=history_id, payroll_threshold_thousands=alpha["macro_payroll_threshold_thousands"],
        maximum_release_age_days=alpha["maximum_release_age_days"], regime_lookback=alpha["regime_lookback_sessions"],
        normal_exposure=sizing["normal_exposure"], defensive_exposure=sizing["defensive_exposure"], sizing=sizing["method"],
        maximum_gross=protocol["risk"]["gross_cap"], initial_cash=execution["initial_cash"],
        commission_bps=execution["commission_bps"], slippage_bps=execution["slippage_bps"])
    key = run(db, "dated-allocation", config, lambda: False, lambda *_: None)
    record = db.get(key, "quant_result")
    if args.export:
        args.export.parent.mkdir(parents=True, exist_ok=True)
        args.export.write_text(canonical(record), encoding="utf-8")
    results = record["results"]
    public = dict(protocol_sha256=digest(protocol), archive_sha256=digest(history["source"]["archive"]),
                  history_id=history_id, decisions=len(results["Decision coverage"]["decisions"]),
                  paired=results["Paired uncertainty"]["intervals"], trials=results["Policy comparisons"]["trials"])
    if args.verify:
        from verify_payroll import verify
        print(f"Verified {verify()} BLS estimates from archived ALFRED levels")
        if public != json.loads((HERE/"result.json").read_text()):
            raise ValueError("Published tables or source fingerprints differ")
        print("Verified published tables and source fingerprints")
    else:
        print(json.dumps(public, indent=2))
    print(f"History {history_id}\nResult {key}", file=sys.stderr)


if __name__ == "__main__":
    main()
