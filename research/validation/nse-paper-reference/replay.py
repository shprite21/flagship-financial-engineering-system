"""Exercise the publisher price check offline using the independently formatted NSE press reports."""
import argparse
from datetime import date, datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace

from run import calendar, daily_sources, read_rows, stored_bytes
from data.nse_bhavcopy import verify_paper_baseline
from evidence.storage import atomic_json


def press_panel(directory, receipts, routes, instruments):
    bars, dates = [], []
    for name in sorted(routes):
        if not name.startswith("press-"):
            continue
        day = date.fromisoformat(name.removeprefix("press-"))
        dates.append(str(day))
        raw = stored_bytes(directory, name, receipts[name], routes)
        for row in read_rows(raw, f"pd{day:%d%m%Y}.csv", "latin-1"):
            symbol = row["SYMBOL"] + ".NS"
            if symbol not in instruments or (row["SERIES"], row["MKT"]) != ("EQ", "N"):
                continue
            bars.append(SimpleNamespace(session=str(day), symbol=symbol, open=float(row["OPEN_PRICE"]),
                high=float(row["HIGH_PRICE"]), low=float(row["LOW_PRICE"]), close=float(row["CLOSE_PRICE"]),
                volume=int(row["NET_TRDQTY"])))
    return bars, dates


def replay(directory, audit, portfolio_baseline=None):
    receipts = audit["source_receipts"]
    routes = daily_sources(calendar(directory, receipts), date.fromisoformat(audit["last_session"]))
    instruments = {s: identity["isin"] for s, identity in audit["instruments"].items()}
    bars, dates = press_panel(directory, receipts, routes, instruments)
    baseline = portfolio_baseline or audit["raw_price_baseline_sha256"]
    at = datetime.now(timezone.utc)
    verify_paper_baseline(directory, baseline, instruments, dates, bars, at=at)
    if len(bars) != len(instruments)*len(dates):
        raise ValueError("Incomplete press replay")
    final = bars[-1]
    final.close = round(final.close + .01, 2)
    try:
        verify_paper_baseline(directory, baseline, instruments, dates, bars, at=at)
    except ValueError as exc:
        expected = f"NSE baseline ClsPric disagrees with FYERS for {final.symbol} on {final.session}"
        if str(exc) != expected:
            raise
    else:
        raise ValueError("Modified input passed the publisher price check")
    return dict(source="Independent-format replay using NSE press files as publisher input",
                raw_price_baseline_sha256=baseline, dates=len(dates), bars=len(bars), matched_fields=len(bars)*5,
                injected_error=dict(symbol=final.symbol, date=final.session, close_change_inr=0.01, rejected=True),
                authenticated_fyers_observations=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--portfolio-baseline")
    args = parser.parse_args()
    result = replay(args.directory, json.loads(args.audit.read_bytes()), args.portfolio_baseline)
    atomic_json(args.output, result)
    print(json.dumps(result))
