"""FYERS daily adapter. Provider access disabled under the reviewed API terms."""
import argparse
from contextlib import closing
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from typing import Literal
from zoneinfo import ZoneInfo

import requests
from pydantic import Field, ValidationError, model_validator

from data.fyers_archive import daily_batches
from data.fyers_policy import require_research_rights
from data.nse_bhavcopy import verify_paper_baseline
from evidence.storage import atomic_json, digest
from paper.models import Action, Bar, Feed, Session, Strict, utc

IST = ZoneInfo("Asia/Kolkata")
ENDPOINT = "https://api-t1.fyers.in/data/history"


class Reference(Strict):
    calendar_version: str = Field(min_length=1)
    rules_version: str = Field(min_length=1)
    calendar_source: str = Field(min_length=5)
    settlement_source: str = Field(min_length=5)
    actions_source: str = Field(min_length=5)
    raw_price_source: str = Field(min_length=5)
    raw_price_baseline_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    price_basis: Literal["raw"]
    actions_complete_through: str
    sessions: list[Session] = Field(min_length=2, max_length=2700)
    actions: list[Action] = Field(default_factory=list)
    # FES symbol to ISIN from the matching NSE/FYERS cash-equity master.
    instruments: dict[str, str] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def check_reference(self):
        if len(set(self.instruments.values())) != len(self.instruments):
            raise ValueError("Duplicate instrument identity")
        for name, isin in self.instruments.items():
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9&-]{0,29}\.NS", name) or not re.fullmatch(r"IN[A-Z0-9]{10}", isin):
                raise ValueError("Supply NSE cash-equity symbols and ISINs")
        if any(a.symbol not in self.instruments for a in self.actions):
            raise ValueError("Corporate action has unknown instrument")
        if any(utc(s.open).astimezone(IST).date().isoformat() != s.date for s in self.sessions):
            raise ValueError("Exchange session date differs from its NSE opening date")
        return self


class HistoryClient:
    def __init__(self):
        require_research_rights()
        app = os.environ.get("FYERS_APP_ID", "")
        token = os.environ.get("FYERS_ACCESS_TOKEN", "")
        if not app or not token:
            raise ValueError("Configure FYERS_APP_ID and FYERS_ACCESS_TOKEN for the data-only publisher")
        self.authorization = app+":"+token
        self.last_call = 0.

    def candles(self, symbol, start, end):
        time.sleep(max(0., 1.25-(time.monotonic()-self.last_call)))
        self.last_call = time.monotonic()
        params = dict(symbol="NSE:"+symbol[:-3]+"-EQ", resolution="D", date_format=1,
                      range_from=start, range_to=end, cont_flag=1)
        try:
            with requests.get(ENDPOINT, params=params, headers={"Authorization":self.authorization},
                              allow_redirects=False, timeout=(5,20), stream=True) as response:
                if response.status_code != 200:
                    raise ValueError(f"FYERS history returned HTTP {response.status_code}. Check entitlement or retry later.")
                data = bytearray()
                for chunk in response.iter_content(65536):
                    data.extend(chunk)
                    if len(data) > 500000:
                        raise ValueError("FYERS response exceeded the daily batch size")
                try:
                    payload = json.loads(data)
                except ValueError:
                    raise ValueError("FYERS returned invalid JSON") from None
        except requests.RequestException:
            raise ValueError("FYERS history transport unavailable") from None
        if not isinstance(payload,dict) or payload.get("s") != "ok" or not isinstance(payload.get("candles"),list):
            raise ValueError("FYERS rejected the history request or returned invalid candles")
        return payload["candles"]


def refresh_bars(symbol, days, sessions, stored, client, clock, cancel):
    """Compare overlapping requests and retain each candle's first backend receipt."""
    for batch in daily_batches(days):
        if cancel():
            raise InterruptedError()
        dates = [day.isoformat() for day in batch]
        candles = client.candles(symbol, dates[0], dates[-1])
        received = clock().isoformat()
        observed = []
        for raw in candles:
            if (not isinstance(raw,list) or len(raw)!=6 or type(raw[0]) is not int
                    or any(type(v) not in (int,float) for v in raw[1:])):
                raise ValueError("Invalid FYERS daily candle")
            day = datetime.fromtimestamp(raw[0],IST).date().isoformat()
            if day not in sessions:
                raise ValueError("Off-calendar FYERS candle")
            observed.append(day)
            session = sessions[day]
            old = stored.get((symbol, day))
            bar = Bar(symbol=symbol, session=day, start=session.open, end=session.close,
                      received_at=old.received_at if old else received,
                      open=raw[1],high=raw[2],low=raw[3],close=raw[4],volume=raw[5])
            if old and old != bar:
                raise ValueError("A published FYERS candle was revised")
            stored[symbol,day] = bar
        if observed != dates:
            raise ValueError("FYERS did not return every requested completed session in order")


def build_feed(reference, client, previous, clock, cancel=lambda:False, *, nse_source_directory=None):
    started = clock()
    if utc(reference.actions_complete_through) < started:
        raise ValueError("Corporate-action coverage has expired")
    sessions = sorted(reference.sessions, key=lambda s: utc(s.open))
    closed = {s.date:s for s in sessions if utc(s.close) <= started}
    if not closed or not any(utc(s.open) > started for s in sessions):
        raise ValueError("Include completed sessions and a future eligible exchange session")
    days = [date.fromisoformat(day) for day in closed]
    # One feed identity per reference universe. Preserve first receipts across process restarts.
    identity = "FYERS V3 NSE cash daily · "+digest(reference.instruments)
    baseline = reference.raw_price_baseline_sha256
    if (baseline is None) != (nse_source_directory is None):
        raise ValueError("NSE baseline needs both its pinned SHA-256 in the reference and its local source directory")
    if baseline:
        identity += " · NSE " + baseline
    previous_bars = {}
    if previous:
        if utc(previous.generated_at) > started:
            raise ValueError("A published feed cannot be replaced by an earlier capture")
        if (previous.source, previous.calendar_version, previous.rules_version) != (
                identity, reference.calendar_version, reference.rules_version):
            raise ValueError("Feed identity or rule version changed. Review existing deployments before replacing their feed.")
        previous_bars = {(b.symbol,b.session):b for b in previous.bars}
        old_sessions = {s.date:s for s in previous.sessions}
        if any(s.date in old_sessions and old_sessions[s.date] != s for s in sessions):
            raise ValueError("A published exchange session was revised")
        if any(b.session not in closed for b in previous.bars):
            raise ValueError("The reference omits previously published history")
        if old_sessions.keys() - {s.date for s in sessions}:
            raise ValueError("A published exchange session was withdrawn. Review pending paper orders before changing calendars.")
        old_actions = {a.id:a for a in reference.actions}
        if any(old_actions.get(a.id) != a for a in previous.actions):
            raise ValueError("A published corporate action was withdrawn or revised")
    bars = []
    for index, symbol in enumerate(reference.instruments):
        if cancel():
            raise InterruptedError()
        first_missing = next((pos for pos, day in enumerate(closed) if (symbol,day) not in previous_bars), None)
        if first_missing is not None:
            # Include the preceding known session to detect omitted market days across restarts.
            refresh_bars(symbol, days[max(0, first_missing-1):], closed, previous_bars, client, clock, cancel)
        elif index == 0:
            refresh_bars(symbol, days[-1:], closed, previous_bars, client, clock, cancel)
        bars.extend(previous_bars[symbol,day] for day in closed)
    if baseline:
        verify_paper_baseline(nse_source_directory, baseline, reference.instruments, closed, bars,
                              at=started, actions=reference.actions)
    generated = clock()
    if (generated < started or any(utc(b.received_at) > generated for b in bars)
            or utc(reference.actions_complete_through) < generated
            or any(started < utc(s.close) <= generated for s in sessions)):
        raise ValueError("Session or action coverage changed during capture. Retry.")
    # A release first published after an opening cannot make inventory sellable at that opening.
    known = {a.id for a in previous.actions} if previous else set()
    last_open = max(utc(s.open) for s in sessions if utc(s.open) <= generated)
    cutoff = max(last_open, utc(previous.generated_at)) if previous else last_open
    for action in reference.actions:
        if action.kind == 'bonus_release' and action.id not in known and utc(action.effective_at) <= cutoff:
            raise ValueError("New bonus credit would backdate availability. Preserve receipt time and use a later release.")
    return Feed(provider="fyers", market="IN", interval="1d", price_basis="raw",source=identity,
                generated_at=generated.isoformat(),calendar_version=reference.calendar_version,
                rules_version=reference.rules_version, actions_complete_through=reference.actions_complete_through,
                actions=reference.actions, sessions=sessions, bars=bars)


def publish(reference_path, directory, client, *, clock=lambda: datetime.now(timezone.utc), nse_source_directory=None):
    reference = Reference.model_validate_json(reference_path.read_bytes())
    directory.mkdir(parents=True, exist_ok=True)
    target = directory/"fyers-IN-1d.json"
    with closing(sqlite3.connect(directory/"fyers-publisher.sqlite", timeout=1)) as lock, lock:
        lock.execute("BEGIN IMMEDIATE")
        previous = Feed.model_validate_json(target.read_bytes()) if target.exists() else None
        feed = build_feed(reference,client,previous,clock,nse_source_directory=nse_source_directory)
        record = feed.model_dump()
        if len(json.dumps(record).encode()) > 32_000_000:
            raise ValueError("Feed exceeds gateway limit")
        receipts = directory/"fyers-reference"
        ref = reference.model_dump(exclude={"raw_price_baseline_sha256"} if not reference.raw_price_baseline_sha256 else set())
        atomic_json(receipts/(digest(ref)+".json"),ref)
        atomic_json(target,record)
    return len(feed.bars)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference",type=Path,required=True)
    parser.add_argument("--capture-history",action="store_true",help="Store a dated research batch using a historical reference")
    parser.add_argument("--directory",type=Path,default=Path(__file__).resolve().parents[3]/".data/paper-feeds")
    parser.add_argument("--watch",action="store_true",help="Poll every three minutes while this process is running")
    parser.add_argument("--nse-source-directory", type=Path, help="Directory of hash-pinned NSE files for a paper reference with a raw-price baseline")
    args = parser.parse_args()
    if args.capture_history:
        if args.watch or args.nse_source_directory:
            raise ValueError("Historical capture runs once. Compare the resulting archive with the NSE audit.")
        from data.fyers_archive import HistoryReference, archive_store, capture
        reference = HistoryReference.model_validate_json(args.reference.read_bytes())
        client = HistoryClient()
        print(capture(reference,client,archive_store(),lambda:datetime.now(timezone.utc)))
        return 0
    client = HistoryClient()
    while True:
        try:
            count = publish(args.reference,args.directory,client,nse_source_directory=args.nse_source_directory)
            print(f"Published {count} completed FYERS bars.",flush=True)
        except (ValueError, OSError, sqlite3.Error) as exc:
            # Print only our own single-line contract errors, never provider payloads or credentials.
            if type(exc) is ValueError and str(exc).startswith(("FYERS ","NSE baseline","A published ","Feed identity","Corporate-action","Include completed","The reference","Session or")):
                print(str(exc),file=sys.stderr,flush=True)
            else:
                print("Publication failed. Check reference, session coverage and provider response.",file=sys.stderr,flush=True)
            if not args.watch:
                return 1
        if not args.watch:
            return 0
        time.sleep(180)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ValidationError:
        sys.exit("Invalid FYERS reference. Check its fields and declared coverage.")
    except (OSError, sqlite3.Error):
        sys.exit("FYERS capture failed. Check the local reference, data store and publisher access.")
    except ValueError as exc:
        sys.exit(str(exc))
