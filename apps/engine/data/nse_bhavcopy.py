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


FIELDS = ("OpnPric", "HghPric", "LwPric", "ClsPric", "TtlTradgVol")


def cash_report(raw: bytes, day: date, instruments: dict[str, str]):
    """Read one unambiguous normal EQ row per FES symbol and pinned ISIN."""
    expected = f"BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv"
    observations = {}
    with ZipFile(BytesIO(raw)) as archive:
        if archive.namelist() != [expected]:
            raise ValueError(f"Unexpected NSE closing report member for {day}")
        with archive.open(expected) as member, TextIOWrapper(member, encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream):
                symbol = row["TckrSymb"] + ".NS"
                if symbol not in instruments or row["SctySrs"] != "EQ":
                    continue
                if (row["TradDt"], row["BizDt"], row["Sgmt"], row["Src"], row["SsnId"],
                    row["ISIN"]) != (str(day), str(day), "CM", "NSE", "F1", instruments[symbol]):
                    raise ValueError(f"Unexpected exchange identity for {symbol} on {day}")
                if symbol in observations:
                    raise ValueError(f"Duplicate NSE cash instrument {symbol} on {day}")
                values = tuple(Decimal(row[k]) for k in FIELDS)
                opening, high, low, close, volume = values
                if (not all(value.is_finite() for value in values) or low <= 0 or
                    low > min(opening, close) or high < max(opening, close) or
                    volume < 0 or volume != volume.to_integral_value()):
                    raise ValueError(f"Invalid exchange OHLCV for {symbol} on {day}")
                observations[symbol] = (values, Decimal(row["LastPric"]), row["FinInstrmId"])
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


def verify_paper_baseline(directory: Path, checksum: str, instruments, completed, bars):
    """Check every selected bar in the pinned historical window before feed publication."""
    manifest = json.loads(_verified_bytes(directory, checksum))
    if not isinstance(manifest, dict) or manifest.get("format") != "nse-cm-udiff-final-v1":
        raise ValueError("NSE baseline has an unknown format")
    sources = manifest.get("reports")
    if not isinstance(sources, dict) or not 1 <= len(sources) <= 2700:
        raise ValueError("NSE baseline requires dated final reports")
    first, last = min(sources), max(sources)
    if {day for day in completed if first <= day <= last} != sources.keys():
        raise ValueError("NSE baseline and completed exchange sessions differ")
    by_day = {}
    for bar in bars:
        if bar.session in sources:
            by_day.setdefault(bar.session, {})[bar.symbol] = bar
    for day, identity in sources.items():
        raw = _verified_bytes(directory, identity)
        try:
            exchange = cash_report(raw, date.fromisoformat(day), instruments)
        except (KeyError, BadZipFile, ArithmeticError) as exc:
            raise ValueError(f"NSE baseline closing report is invalid for {day}") from exc
        observations = by_day.get(day, {})
        if observations.keys() != instruments.keys():
            raise ValueError(f"NSE baseline lacks matching publisher bars on {day}")
        for symbol, bar in observations.items():
            values = (bar.open, bar.high, bar.low, bar.close, bar.volume)
            for field, provider, official in zip(FIELDS, values, exchange[symbol][0], strict=True):
                if Decimal(str(provider)) != official:
                    raise ValueError(f"NSE baseline {field} disagrees with FYERS for {symbol} on {day}")
