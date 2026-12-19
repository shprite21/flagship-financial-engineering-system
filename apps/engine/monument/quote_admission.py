"""Offline source inventory and admissibility audit for built-in NIFTY snapshots."""
from collections import Counter
from datetime import timedelta
from pathlib import Path

from data.fyers_policy import RESTRICTION, TERMS
from data.synthetic_chain import EXPIRIES, STEPS, SyntheticChain
from evidence.storage import canonical, digest
from monument import snapshots
from monument.chain import MAX_AGE_MS

POLICY = "monument-synthetic-quote-admission-v1"
MAX_EXPORT_BYTES = 8_000_000
MAX_EVENT_SKEW_US = 500_000  # Fixture assumption, not a production data SLA.


def source_inventory():
    """Public-document observations, never an authorization record."""
    return {
        "policy": POLICY,
        "market_research": "blocked",
        "execution": "disabled",
        "sources": [
            {
                "id": "synthetic-v1", "status": "synthetic-only",
                "scope": "Built-in deterministic snapshots; local fault and replay tests only.",
            },
            {
                "id": "fyers", "status": "restricted",
                "scope": RESTRICTION, "docs": [TERMS],
            },
            {
                "id": "upstox-chain", "status": "unverified",
                "scope": "Current bid/ask and displayed sizes documented. Clock fidelity, packet "
                         "continuity, dated terms and actual authorized capture not verified.",
                "docs": [
                    "https://upstox.com/developer/api-documentation/get-pc-option-chain/",
                    "https://upstox.com/developer/api-documentation/api-usage-policy/",
                ],
            },
            {
                "id": "upstox-expired-candles", "status": "not-quote-history",
                "scope": "Timestamped OHLCV and open interest, not historical bid/ask or sizes.",
                "docs": [
                    "https://upstox.com/developer/api-documentation/get-expired-historical-candle-data/",
                ],
            },
            {
                "id": "nse-final-reports", "status": "coverage-only",
                "scope": "Separate final reports and archive receipt ledger; no intraday books "
                         "or historical client quote arrival times.",
            },
            {
                "id": "nse-historical-order-trade", "status": "unverified",
                "scope": "Separate exchange-time order/trade product. Need a permitted sample, "
                         "sequence and book reconstruction validation. Cannot recover original "
                         "client receipt times from exchange stamps.",
                "docs": ["https://www.nseindia.com/market-data/eod-historical-data-subscription"],
            },
        ],
        "real_data_requirements": [
            "Verified purpose-specific rights and a local retention/export boundary",
            "Authorized actual sample and independent dated contract master reconciliation",
            "Recorded exchange/source and local receipt times plus clock/sequence diagnostics",
            "Receipt- and event-time coverage across sessions, expiries and faults",
            "Two-sided prices and sizes with verified price, lot, multiplier and size units",
        ],
    }


def _us(delta):
    return delta // timedelta(microseconds=1)


def _clock(observation, cutoff):
    return {
        "event_age_us": _us(cutoff - observation.event),
        "receipt_age_us": _us(cutoff - observation.received),
        "receipt_delay_us": _us(observation.received - observation.event),
    }


def _report(package):
    capture = package.body.inputs
    if capture != SyntheticChain().snapshot(capture.cycle, capture.scenario):
        raise ValueError("Only the exact built-in synthetic fixture is admitted")
    result = package.body.result
    reference_names = ("spot", "future", "vix")
    observations = {name: getattr(capture, name) for name in reference_names}
    clocks = {name: _clock(item, capture.cutoff) for name, item in observations.items()}
    reference_skew = _us(max(item.event for item in observations.values()) -
                         min(item.event for item in observations.values()))
    blockers = {f"stale_{name}" for name, clock in clocks.items()
                if clock["event_age_us"] > MAX_AGE_MS * 1000}
    if reference_skew > MAX_EVENT_SKEW_US:
        blockers.add("reference_event_skew")
    rows, issues = [], Counter()
    for leg in result.legs:
        instrument, q = leg.instrument, leg.quote
        reasons = set(leg.reasons)
        clock, skew = None, None
        if q is not None:
            clock = _clock(q, capture.cutoff)
            skew = max(abs(_us(q.event - item.event)) for item in observations.values())
            if skew > MAX_EVENT_SKEW_US:
                reasons.add("quote_reference_event_skew")
            # In this fixture, displayed sizes are underlying units, as is lot;
            # a cash multiplier affects valuation but never the displayed size.
            if min(q.bid_size or 0, q.ask_size or 0) < instrument.lot:
                reasons.add("insufficient_displayed_size")
        issues.update(reasons)
        rows.append({
            "contract": instrument.contract, "instrument_version": instrument.version(),
            "clock": clock, "max_reference_event_skew_us": skew, "reasons": sorted(reasons),
        })
    ready = sum(not row["reasons"] for row in rows) if not blockers else 0
    return {
        "policy": POLICY, "snapshot": package.id, "provider": capture.provider,
        "rights": capture.rights, "cutoff_utc": capture.cutoff.isoformat(),
        "cycle": capture.cycle, "scenario": capture.scenario,
        "fixture_identity_verified": True, "classification": "synthetic-only",
        "execution": "disabled", "signal": "NO SIGNAL", "market_research": "blocked",
        "whole_fixture_quote_study": "admitted" if ready == len(rows) else "blocked",
        "event_age_limit_us": MAX_AGE_MS * 1000,
        "event_skew_limit_us": MAX_EVENT_SKEW_US,
        "reference_event_skew_us": reference_skew, "reference_clocks": clocks,
        "reference_blockers": sorted(blockers), "per_leg_blocker_counts": dict(issues),
        "expected_legs": len(rows), "received_legs": len(capture.quotes),
        "quote_study_eligible_legs": ready, "legs": rows,
    }


def fixture_report(cycle, scenario):
    capture = SyntheticChain().snapshot(cycle, scenario)
    body = snapshots.compute(capture)
    key = digest(dict(kind=snapshots.KIND, body=body.model_dump(mode="json")))
    return _report(snapshots.Package(id=key, body=body))


def export_report(raw):
    if not 0 < len(raw) <= MAX_EXPORT_BYTES:
        raise ValueError("Invalid export size")
    return _report(snapshots.replay(raw))


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sources", help="Report documented capabilities; none admit real quotes.")
    fixture = commands.add_parser("fixture", help="Check a built-in synthetic snapshot.")
    fixture.add_argument("--cycle", choices=tuple(EXPIRIES), default="weekly")
    fixture.add_argument("--scenario", choices=STEPS, default="fresh")
    saved = commands.add_parser("snapshot", help="Check one local canonical synthetic export.")
    saved.add_argument("path", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "sources":
            result = source_inventory()
        elif args.command == "fixture":
            result = fixture_report(args.cycle, args.scenario)
        elif args.path.is_file():
            with args.path.open("rb") as stream:
                result = export_report(stream.read(MAX_EXPORT_BYTES + 1))
        else:
            raise ValueError("Expected a regular local export")
    except (OSError, ValueError):
        parser.error("Local quote admission failed: invalid input, source identity or fixture.")
    print(canonical(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
