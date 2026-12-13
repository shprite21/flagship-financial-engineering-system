"""Pin dated EQ reports and compare optional immutable archive slices. No network access."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from identity import HERE, STORE, SOURCES, audit, verify_receipts
from capture import LAST_SESSION, EXTENDED_SESSION
from data.fyers_archive import archive_store
from data.nse_bhavcopy import DATED_FORMAT, PORTFOLIO_FORMAT, compare_pinned_archive, read_baseline
from evidence.storage import atomic_json, digest


def recent_window(store, directory, roster, events, receipts, at, archive, extend, warmup=False):
    summary = json.loads((HERE / (f"result-{EXTENDED_SESSION}.json" if extend else "result.json")).read_bytes())
    sources = {**json.loads((directory / "receipts.json").read_bytes()),
               **json.loads((directory / "daily-receipts.json").read_bytes())}
    if extend:
        sources.update(json.loads((directory / f"extension-{EXTENDED_SESSION}.json").read_bytes()))
    if digest(sources) != summary["source_receipts_sha256"]:
        raise ValueError("Session receipts differ from pinned NSE audit")
    original = (directory / summary["raw_price_baseline_sha256"]).read_bytes()
    if digest(original) != summary["raw_price_baseline_sha256"]:
        raise ValueError("Original baseline differs from pinned NSE audit")
    reports = json.loads(original)["reports"]
    if warmup:
        from warmup import inputs, verify_receipts
        if not extend:
            raise ValueError("Warmup requires the December 11 release")
        sessions, _, earlier = inputs(directory, False)
        verify_receipts(earlier, json.loads((HERE / "warmup-receipts.json").read_bytes()))
        sources.update(earlier)
        reports.update({str(r["date"]): earlier[f"close-{r['date']}"]["sha256"] for r in sessions})
    proof = {d:sources["exchange_close" if d == str(LAST_SESSION) else "close-"+d] for d in reports}
    instruments = dict(roster)
    for event in events:
        instruments[event["symbol"]+".NS"] = event["new_isin"]
        for name in (event["listing"],event["adjustment"]):
            proof[name] = receipts[name]
            checksum = receipts[name]["sha256"]
            raw = (store/checksum).read_bytes()
            if digest(raw) != checksum:
                raise ValueError("Notice checksum differs")
            if not (directory/checksum).exists():
                with (directory/checksum).open("xb") as output:
                    output.write(raw)
    manifest = dict(format=PORTFOLIO_FORMAT, formation=roster, reports=reports, legacy_sessions=[],
                    audit=dict(events=events, sources=proof))
    key = digest(manifest)
    if not (directory/key).exists():
        atomic_json(directory/key,manifest)
    prices, identities = read_baseline(directory,key,instruments,sorted(reports),at=at)
    comparison = compare_pinned_archive(directory,key,archive,at,symbols=list(instruments)) if archive else None
    return {summary["last_session"]:dict(baseline_sha256=key, identities=identities, ending_identifiers=instruments,
            raw_fields_read=sum(len(rows)*5 for rows in prices.values()),provider_comparison=comparison)}


def build_windows(store, at, archive=None, *, portfolio=None, recent=None, extend=False, warmup=False):
    if (warmup or portfolio == "etf") and not recent:
        raise ValueError("Warmup and ETF windows require a recent source directory")
    receipts = json.loads((store / "receipts.json").read_bytes())
    pinned = json.loads((HERE / "identity.json").read_bytes())
    verify_receipts(receipts, pinned["sources"], SOURCES)
    result = audit(receipts, store)
    if result != {**pinned, "sources":receipts}:
        raise ValueError("Identity audit differs from published record")
    changes = json.loads((HERE / "result.json").read_bytes())["changed_since_formation"]
    protocol = json.loads((HERE.parent / "nse-momentum/protocol.json").read_bytes())
    roster = dict(protocol["selection_isins_as_of_formation"])
    if portfolio == "etf":
        roster = {}
    if portfolio in ("research", "etf"):
        # The ETF identifier is checked directly against each dated EQ file.
        roster[protocol["benchmark"]] = "INF204KB14I2"
    windows = {}
    prior = []
    for event in sorted(result["events"], key=lambda e:e["trade_ex_date"]):
        symbol = event["symbol"] + ".NS"
        if symbol not in roster:
            continue
        days = [r["session"] for r in event["checks"]]
        prior.append(dict(event, old_isin=changes[symbol]["formation"], new_isin=changes[symbol]["current"]))
        if recent:
            continue
        if archive is not None:
            if symbol not in archive["reference"]["instruments"] and not portfolio:
                continue
            if not set(days).intersection(archive["reference"]["sessions"]):
                continue
        keys = [*days, event["listing"], event["adjustment"]]
        manifest = dict(format=DATED_FORMAT, formation={symbol:changes[symbol]["formation"]},
                        changes={symbol:changes[symbol]}, legacy_sessions=[d for d in days if d.startswith("2022-")],
                        reports={d:receipts[d]["sha256"] for d in days},
                        audit=dict(events=[event], sources={k:receipts[k] for k in keys}))
        instruments = {symbol:changes[symbol]["current"]}
        if portfolio:
            instruments = dict(roster)
            for transition in prior:
                instruments[transition["symbol"]+".NS"] = transition["new_isin"]
                keys.extend([transition["listing"],transition["adjustment"]])
            manifest.update(format=PORTFOLIO_FORMAT, formation=roster,
                            audit=dict(events=list(prior), sources={k:receipts[k] for k in keys}))
            del manifest["changes"]
        key = digest(manifest)
        if not (store / key).exists():
            atomic_json(store / key, manifest)
        prices, identities = read_baseline(store, key, instruments, days, at=at)
        label = event["trade_ex_date"] if portfolio else symbol
        windows[label] = dict(baseline_sha256=key, identities=identities, ending_identifiers=instruments,
                              raw_fields_read=sum(len(rows)*5 for rows in prices.values()), provider_comparison=None)
        if archive is not None:
            windows[label]["provider_comparison"] = compare_pinned_archive(store, key, archive, at, symbols=list(instruments))
    if recent:
        if not portfolio:
            raise ValueError("Choose a portfolio for the recent NSE audit")
        return recent_window(store,recent,roster,prior,receipts,at,archive,extend,warmup)
    if not windows:
        raise ValueError("No transition security in the supplied archive")
    return windows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=STORE)
    parser.add_argument("--archive-id")
    parser.add_argument("--portfolio", choices=["stocks","research","etf"])
    parser.add_argument("--warmup", action="store_true", help="Add June through August to --recent --extend")
    parser.add_argument("--recent", type=Path, help="Use the pinned 66-session source directory")
    parser.add_argument("--extend", action="store_true", help="Include the four additional verified sessions")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.extend and not args.recent:
        parser.error("--extend requires --recent")
    archive = archive_store().get(args.archive_id,"fyers_history") if args.archive_id else None
    at = datetime.now(timezone.utc)
    windows = build_windows(args.store, at, archive, portfolio=args.portfolio, recent=args.recent,
                            extend=args.extend, warmup=args.warmup)
    report = dict(archive_id=args.archive_id, cutoff=at.isoformat(), portfolio=args.portfolio, windows=windows)
    path = args.output / ("identity-windows-" + digest(report) + ".json")
    atomic_json(path, report)
    print(path)
    for symbol, window in windows.items():
        print(symbol, window["baseline_sha256"], window["raw_fields_read"], "NSE fields")
    if archive is None:
        print("No provider comparison performed.")
    elif any(w["provider_comparison"]["mismatch_count"] for w in windows.values()):
        raise SystemExit("Raw provider fields differ. See saved comparison.")
