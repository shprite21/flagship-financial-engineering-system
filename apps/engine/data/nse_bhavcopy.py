"""Verify raw FYERS research candles against final NSE capital-market reports."""
import csv
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO, TextIOWrapper
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo
from data.nse_identity import IdentityBook


FIELDS = ("OpnPric", "HghPric", "LwPric", "ClsPric", "TtlTradgVol")


def cash_report(raw: bytes, day: date, instruments: dict[str, str], *, legacy=False):
    """Read one unambiguous normal EQ row per FES symbol and pinned ISIN."""
    expected = f"BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv"
    if legacy:
        month = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()[day.month-1]
        expected = f"cm{day:%d}{month}{day.year}bhav.csv"
    observations = {}
    with ZipFile(BytesIO(raw)) as archive:
        if archive.namelist() != [expected]:
            raise ValueError(f"Unexpected NSE closing report member for {day}")
        with archive.open(expected) as member, TextIOWrapper(member, encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream):
                if legacy:
                    if row["SYMBOL"] + ".NS" not in instruments or row["SERIES"] != "EQ":
                        continue
                    if row["TIMESTAMP"] != f"{day:%d}-{month}-{day.year}":
                        raise ValueError(f"Unexpected legacy report date for {day}")
                    symbol = row["SYMBOL"] + ".NS"
                    if row["ISIN"] != instruments[symbol]:
                        raise ValueError(f"Unexpected exchange identity for {symbol} on {day}")
                    fields = ("OPEN", "HIGH", "LOW", "CLOSE", "TOTTRDQTY")
                    last, token = row["LAST"], None
                else:
                    symbol = row["TckrSymb"] + ".NS"
                    if symbol not in instruments or row["SctySrs"] != "EQ":
                        continue
                    if (row["TradDt"], row["BizDt"], row["Sgmt"], row["Src"], row["SsnId"],
                        row["ISIN"]) != (str(day), str(day), "CM", "NSE", "F1", instruments[symbol]):
                        raise ValueError(f"Unexpected exchange identity for {symbol} on {day}")
                    fields = FIELDS
                    last, token = row["LastPric"], row["FinInstrmId"]
                if symbol in observations:
                    raise ValueError(f"Duplicate NSE cash instrument {symbol} on {day}")
                values = tuple(Decimal(row[k]) for k in fields)
                opening, high, low, close, volume = values
                if (not all(value.is_finite() for value in values) or low <= 0 or
                    low > min(opening, close) or high < max(opening, close) or
                    volume < 0 or volume != volume.to_integral_value()):
                    raise ValueError(f"Invalid exchange OHLCV for {symbol} on {day}")
                observations[symbol] = (values, Decimal(last), token)
    if observations.keys() != instruments.keys():
        raise ValueError(f"Missing NSE EQ instruments on {day}: {sorted(instruments.keys() - observations.keys())}")
    return observations


def compare_archive(archive, instruments, expected):
    """Require identical scope, session labels and OHLCV in exchange price/quantity units."""
    days = list(expected)
    if (archive["reference"]["instruments"] != instruments or archive["reference"]["sessions"] != days
            or set(archive["candles"]) != set(instruments)):
        raise ValueError("FYERS archive covers different instruments or sessions")
    checks, mismatches = 0, []
    for symbol, candles in archive["candles"].items():
        if len(candles) != len(days):
            raise ValueError(f"Incomplete FYERS candle series for {symbol}")
        for day, candle in zip(days, candles, strict=True):
            if len(candle) != 6 or datetime.fromtimestamp(candle[0], ZoneInfo("Asia/Kolkata")).date().isoformat() != day:
                raise ValueError(f"Invalid FYERS candle date for {symbol} on {day}")
            for field, value, exchange in zip(FIELDS, candle[1:], expected[day][symbol][0], strict=True):
                checks += 1
                if Decimal(str(value)) != exchange:
                    mismatches.append(dict(symbol=symbol, date=day, field=field, fyers=str(value), exchange=str(exchange)))
    return dict(fields_compared=checks, mismatch_count=len(mismatches), mismatches=mismatches)


def _verified_bytes(directory, checksum):
    if not isinstance(checksum, str) or not re.fullmatch("[0-9a-f]{64}", checksum):
        raise ValueError("NSE baseline contains an invalid checksum")
    raw = (directory / checksum).read_bytes()
    if sha256(raw).hexdigest() != checksum:
        raise ValueError("NSE baseline source checksum mismatch")
    return raw


DATED_FORMAT = "nse-cm-dated-eq-v2"
PORTFOLIO_FORMAT = "nse-cm-portfolio-eq-v3"


def _portfolio_ids(directory, manifest, instruments, at, sessions, actions):
    """Resolve a sequence of changes from the original EQ roster without filling unobserved dates."""
    if not at or at.utcoffset() is None:
        raise ValueError("NSE baseline requires an explicit receipt cutoff")
    formation, reports = manifest["formation"], manifest["reports"]
    if (not formation or set(formation) != set(instruments) or len(set(formation.values())) != len(instruments)
            or any(not re.fullmatch(r"IN[A-Z0-9]{9}[0-9]", isin) for isin in formation.values())):
        raise ValueError("NSE baseline instrument scope differs")
    first, last = min(reports), max(reports)
    sources = manifest["audit"]["sources"]
    if not set(manifest["legacy_sessions"]).issubset(reports):
        raise ValueError("NSE baseline legacy report scope differs")
    chains = {symbol:[] for symbol in instruments}
    owners = {isin:symbol for symbol,isin in formation.items()}
    used_notices = set()
    expected_actions = []
    for event in sorted(manifest["audit"]["events"], key=lambda e:e["trade_ex_date"]):
        symbol = event["symbol"] + ".NS"
        chain = chains[symbol]
        day, switch = event["trade_ex_date"], event["first_new_file_date"]
        for value in (day, switch, event["listing_date"]):
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError("NSE baseline requires ISO event dates")
        old = chain[-1]["new_isin"] if chain else formation[symbol]
        new = event["new_isin"]
        if (event["old_isin"] != old or new in owners or not re.fullmatch(r"IN[A-Z0-9]{9}[0-9]", new)
                or event["listing_date"] >= day or day > switch or day > last
                or (chain and chain[-1]["first_new_file_date"] >= day)):
            raise ValueError("NSE baseline broken or overlapping identifier chain")
        owners[new] = symbol
        for name in (event["listing"], event["adjustment"]):
            receipt = sources[name]
            if (symbol, receipt["sha256"]) in used_notices:
                raise ValueError("NSE baseline reused notice for a different action")
            used_notices.add((symbol, receipt["sha256"]))
            _verified_bytes(directory, receipt["sha256"])
            captured = datetime.fromisoformat(receipt["captured_utc"])
            if captured.utcoffset() is None or captured > at:
                raise ValueError("NSE baseline notice unavailable at cutoff")
            if name == event["listing"] and captured.astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat() < event["listing_date"]:
                raise ValueError("NSE baseline notice predates publication")
        chain.append(event)
        split, bonus = event["split_multiple"], event["bonus_per_post_split_share"]
        if any(type(v) is not int or v <= 0 for v in (split,bonus)) or split*(1+bonus) != event["combined_multiple"]:
            raise ValueError("NSE baseline adjustment ratio differs")
        if day >= first:
            if day not in reports:
                raise ValueError("NSE baseline missing ex-date report")
            if actions is not None:
                opening = datetime.fromisoformat(sessions[day].open)
                expected_actions.extend([(symbol, "split", split, opening), (symbol, "bonus", bonus, opening)])
    if actions is not None:
        actual = []
        for action in actions:
            effective = datetime.fromisoformat(action.effective_at)
            if action.kind in ("split","bonus") and first <= effective.astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat() <= last:
                actual.append((action.symbol, action.kind, action.amount, effective))
        if sorted(actual) != sorted(expected_actions):
            raise ValueError("NSE baseline requires each split and bonus exactly once at its ex-date open")
    identities = {}
    for day, checksum in sorted(reports.items()):
        source = sources[day]
        captured = datetime.fromisoformat(source["captured_utc"])
        if (captured.utcoffset() is None or captured > at or source["sha256"] != checksum
                or captured.astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat() < day):
            raise ValueError("NSE baseline report unavailable or mismatched at cutoff")
        identities[day] = {}
        for symbol, chain in chains.items():
            reported = formation[symbol]
            trade, notice = None, None
            for event in chain:
                if event["trade_ex_date"] > day:
                    break
                notice = sources[event["listing"]]["sha256"]
                trade = event["new_isin"]
                if day >= event["first_new_file_date"]:
                    reported = trade
            if day == last and (trade or reported) != instruments[symbol]:
                raise ValueError("NSE baseline ending identifier differs")
            identities[day][symbol] = dict(session=day, security_id="NSE:EQ:"+formation[symbol],
                reported_isin=reported, trade_isin=trade, notice_hash=notice, report_hash=checksum,
                discrepancy=None if trade is None else reported != trade)
    return identities


def _dated_ids(directory, manifest, instruments, at, sessions, actions):
    audit = manifest["audit"]
    if not at or at.utcoffset() is None:
        raise ValueError("NSE baseline requires an explicit receipt cutoff")
    events = audit["events"]
    first, last = min(manifest["reports"]), max(manifest["reports"])
    if not isinstance(manifest["legacy_sessions"], list) or not set(manifest["legacy_sessions"]).issubset(manifest["reports"]):
        raise ValueError("NSE baseline legacy report scope differs")
    if {e["symbol"]+".NS" for e in events} != set(instruments) or len(events) != len(instruments):
        raise ValueError("NSE baseline instrument scope differs")
    book = IdentityBook.from_audit(audit, manifest["formation"], manifest["changes"])
    ids = {}
    for event in events:
        symbol = event["symbol"]+".NS"
        day = event["trade_ex_date"]
        if (day not in manifest["reports"] or
                {r["session"] for r in event["checks"]} != set(manifest["reports"])):
            raise ValueError("NSE baseline identity coverage differs")
        for name in (event["listing"], event["adjustment"]):
            receipt = audit["sources"][name]
            _verified_bytes(directory, receipt["sha256"])
            captured = datetime.fromisoformat(receipt["captured_utc"])
            if captured.utcoffset() is None or captured > at:
                raise ValueError("NSE baseline notice unavailable at cutoff")
        split, bonus = event["split_multiple"], event["bonus_per_post_split_share"]
        if any(type(v) is not int or v <= 0 for v in (split, bonus)) or split*(1+bonus) != event["combined_multiple"]:
            raise ValueError("NSE baseline adjustment ratio differs")
        if actions is not None:
            opening = datetime.fromisoformat(sessions[day].open)
            actual = []
            for action in actions:
                if action.symbol != symbol or action.kind not in ("split", "bonus"):
                    continue
                effective = datetime.fromisoformat(action.effective_at)
                if first <= effective.astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat() <= last:
                    actual.append((action.kind, action.amount, effective))
            if sorted(actual) != [("bonus", bonus, opening), ("split", split, opening)]:
                raise ValueError("NSE baseline requires separate split and bonus exactly once at the ex-date open")
        for session, checksum in manifest["reports"].items():
            row = book.resolve(event["symbol"], date.fromisoformat(session), at)
            if row["report_hash"] != checksum or not row["trade_isin"]:
                raise ValueError("NSE baseline report unavailable or mismatched at cutoff")
            if session == last and row["trade_isin"] != instruments[symbol]:
                raise ValueError("NSE baseline ending trade identifier differs")
            ids.setdefault(session, {})[symbol] = row
    return ids


def read_baseline(directory, checksum, instruments, completed, *, at=None, actions=None):
    manifest = json.loads(_verified_bytes(directory, checksum))
    if not isinstance(manifest, dict) or manifest.get("format") not in ("nse-cm-udiff-final-v1", DATED_FORMAT, PORTFOLIO_FORMAT):
        raise ValueError("NSE baseline has an unknown format")
    sources = manifest.get("reports")
    if not isinstance(sources, dict) or not 1 <= len(sources) <= 2700:
        raise ValueError("NSE baseline requires dated final reports")
    if any(date.fromisoformat(day).isoformat() != day for day in sources):
        raise ValueError("NSE baseline requires ISO session dates")
    first, last = min(sources), max(sources)
    if {day for day in completed if first <= day <= last} != sources.keys():
        raise ValueError("NSE baseline and completed exchange sessions differ")
    identities = {}
    if manifest["format"] in (DATED_FORMAT, PORTFOLIO_FORMAT):
        try:
            resolver = _portfolio_ids if manifest["format"] == PORTFOLIO_FORMAT else _dated_ids
            identities = resolver(directory, manifest, instruments, at, completed, actions)
        except (KeyError, TypeError, AttributeError, IndexError) as exc:
            raise ValueError("NSE baseline has malformed identity evidence") from exc
    expected = {}
    for day, identity in sorted(sources.items()):
        raw = _verified_bytes(directory, identity)
        mapping = {k:v["reported_isin"] for k,v in identities[day].items()} if identities else instruments
        legacy = bool(identities) and day in manifest["legacy_sessions"]
        try:
            expected[day] = cash_report(raw, date.fromisoformat(day), mapping, legacy=legacy)
        except (KeyError, BadZipFile, ArithmeticError) as exc:
            raise ValueError(f"NSE baseline closing report is invalid for {day}") from exc
    return expected, identities


def compare_pinned_archive(directory, checksum, archive, at, *, symbols=None):
    """Compare only the pinned window, retaining every disagreement and dated identifier."""
    ref = archive["reference"]
    days = ref["sessions"]
    if set(archive["candles"]) != set(ref["instruments"]):
        raise ValueError("FYERS archive instrument coverage differs")
    instruments = ref["instruments"]
    if symbols is not None:
        if not symbols or not set(symbols).issubset(instruments):
            raise ValueError("Requested security absent from archive")
        instruments = {s:instruments[s] for s in symbols}
    expected, identities = read_baseline(directory, checksum, instruments, days, at=at)
    if days != sorted(set(days)) or any(len(rows) != len(days) for rows in archive["candles"].values()):
        raise ValueError("Incomplete or duplicate FYERS archive sessions")
    selected = [i for i,day in enumerate(days) if day in expected]
    sample = dict(reference=dict(instruments=instruments,sessions=list(expected)),
                  candles={s:[archive["candles"][s][i] for i in selected] for s in instruments})
    return dict(baseline_sha256=checksum, identities=identities, checked_sessions=list(expected),
                unchecked_sessions=len(days)-len(expected), unchecked_symbols=sorted(set(archive["candles"])-set(instruments)),
                **compare_archive(sample, instruments, expected))


def verify_paper_baseline(directory: Path, checksum: str, instruments, completed, bars, *, at=None, actions=()):
    """Check every selected bar in the pinned historical window before feed publication."""
    expected, _ = read_baseline(directory, checksum, instruments, completed, at=at, actions=actions)
    by_day = {}
    for bar in bars:
        if bar.session in expected:
            if bar.symbol in by_day.setdefault(bar.session, {}):
                raise ValueError("NSE baseline has duplicate publisher bars")
            by_day[bar.session][bar.symbol] = bar
    for day, exchange in expected.items():
        observations = by_day.get(day, {})
        if observations.keys() != instruments.keys():
            raise ValueError(f"NSE baseline lacks matching publisher bars on {day}")
        for symbol, bar in observations.items():
            values = (bar.open, bar.high, bar.low, bar.close, bar.volume)
            for field, provider, official in zip(FIELDS, values, exchange[symbol][0], strict=True):
                if Decimal(str(provider)) != official:
                    raise ValueError(f"NSE baseline {field} disagrees with FYERS for {symbol} on {day}")
