"""Pin dated EQ reports and compare optional immutable archive slices. No network access."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from identity import HERE, STORE, SOURCES, audit, verify_receipts
from data.fyers_archive import archive_store
from data.nse_bhavcopy import DATED_FORMAT, compare_pinned_archive, read_baseline
from evidence.storage import atomic_json, digest


def build_windows(store, at, archive=None):
    receipts = json.loads((store / "receipts.json").read_bytes())
    pinned = json.loads((HERE / "identity.json").read_bytes())
    verify_receipts(receipts, pinned["sources"], SOURCES)
    result = audit(receipts, store)
    if result != {**pinned, "sources":receipts}:
        raise ValueError("Identity audit differs from published record")
    changes = json.loads((HERE / "result.json").read_bytes())["changed_since_formation"]
    windows = {}
    for event in result["events"]:
        symbol = event["symbol"] + ".NS"
        if archive is not None and symbol not in archive["reference"]["instruments"]:
            continue
        days = [r["session"] for r in event["checks"]]
        keys = [*days, event["listing"], event["adjustment"]]
        manifest = dict(format=DATED_FORMAT, formation={symbol:changes[symbol]["formation"]},
                        changes={symbol:changes[symbol]}, legacy_sessions=[d for d in days if d.startswith("2022-")],
                        reports={d:receipts[d]["sha256"] for d in days},
                        audit=dict(events=[event], sources={k:receipts[k] for k in keys}))
        key = digest(manifest)
        if not (store / key).exists():
            atomic_json(store / key, manifest)
        prices, identities = read_baseline(store, key, {symbol:changes[symbol]["current"]}, days, at=at)
        windows[symbol] = dict(baseline_sha256=key, identities=identities,
                               raw_fields_read=len(prices)*5, provider_comparison=None)
        if archive is not None:
            windows[symbol]["provider_comparison"] = compare_pinned_archive(store, key, archive, at, symbols=[symbol])
    if not windows:
        raise ValueError("No transition security in the supplied archive")
    return windows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=STORE)
    parser.add_argument("--archive-id")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    archive = archive_store().get(args.archive_id,"fyers_history") if args.archive_id else None
    at = datetime.now(timezone.utc)
    windows = build_windows(args.store, at, archive)
    report = dict(archive_id=args.archive_id, cutoff=at.isoformat(), windows=windows)
    path = args.output / ("identity-windows-" + digest(report) + ".json")
    atomic_json(path, report)
    print(path)
    for symbol, window in windows.items():
        print(symbol, window["baseline_sha256"], window["raw_fields_read"], "NSE fields")
    if archive is None:
        print("No provider comparison performed.")
    elif any(w["provider_comparison"]["mismatch_count"] for w in windows.values()):
        raise SystemExit("Raw provider fields differ. See saved comparison.")
