"""Dated NIFTY report coverage. No inference of listed, executable or continuous series."""
import csv
from collections import defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO, TextIOWrapper
import re
from typing import Literal
from zipfile import ZipFile

from pydantic import Field, model_validator

from data.index_chain import Count, Digest, Instant, Record
from evidence.storage import digest

HEADER = ("TradDt BizDt Sgmt Src FinInstrmTp FinInstrmId ISIN TckrSymb SctySrs XpryDt "
          "FininstrmActlXpryDt StrkPric OptnTp FinInstrmNm OpnPric HghPric LwPric ClsPric "
          "LastPric PrvsClsgPric UndrlygPric SttlmPric OpnIntrst ChngInOpnIntrst TtlTradgVol "
          "TtlTrfVal TtlNbOfTxsExctd SsnId NewBrdLotQty Rmks Rsvd1 Rsvd2 Rsvd3 Rsvd4").split()


class Expiry(Record):
    expiry: date
    calls: Count
    puts: Count
    pairs: Count
    one_sided: Count
    zero_volume: Count

    @model_validator(mode="after")
    def reconcile(self):
        rows = self.calls + self.puts
        if (not rows or rows != self.pairs * 2 + self.one_sided or self.pairs > min(self.calls, self.puts)
                or self.zero_volume > rows):
            raise ValueError("Inconsistent expiry coverage")
        return self


class Report(Record):
    session: date
    received: Instant
    archive: Digest
    identity_map: Digest
    expiries: tuple[Expiry, ...] = Field(min_length=1, max_length=100)
    futures: tuple[date, ...] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def ordered(self):
        for dates in (self.futures, tuple(x.expiry for x in self.expiries)):
            if dates != tuple(sorted(set(dates))) or dates[0] < self.session:
                raise ValueError("Invalid reported maturities")
        if self.received.date() < self.session:
            raise ValueError("Archive received before session")
        return self


class Coverage(Record):
    schema_version: Literal[1] = 1
    provider: Literal["NSE-FO"] = "NSE-FO"
    classification: Literal["retrospective-report-only"] = "retrospective-report-only"
    execution: Literal["disabled"] = "disabled"
    parser_sha256: Digest
    receipt_set: Digest
    reports: tuple[Report, ...] = Field(min_length=1, max_length=366)
    distinct_tokens: Count
    reused_tokens: Count
    options: Count
    futures: Count
    zero_volume: Count
    one_sided: Count

    @model_validator(mode="after")
    def totals(self):
        dates = [r.session for r in self.reports]
        expiries = [e for r in self.reports for e in r.expiries]
        if (sorted(set(dates)) != dates or self.reused_tokens > self.distinct_tokens
                or self.options != sum(e.calls + e.puts for e in expiries)
                or self.futures != sum(len(r.futures) for r in self.reports)
                or self.zero_volume != sum(e.zero_volume for e in expiries)
                or self.one_sided != sum(e.one_sided for e in expiries)):
            raise ValueError("Report totals disagree")
        return self

    def as_of(self, cutoff):
        """Retrospective visibility follows each actual receipt, even for older sessions."""
        if cutoff.tzinfo is None or cutoff.utcoffset().total_seconds():
            raise ValueError("UTC cutoff required")
        return tuple(r for r in self.reports if r.received <= cutoff)


def amount(value):
    if not re.fullmatch(r"\d{1,12}(?:\.\d{1,8})?", value):
        raise ValueError("Invalid price")
    return Decimal(value)


def quantity(value, signed=False):
    if not re.fullmatch(r"-?\d{1,15}" if signed else r"\d{1,15}", value):
        raise ValueError("Invalid quantity")
    return int(value)


def report_name(day):
    return f"BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv"


def read_report(raw, day, received):
    """Read the complete CSV. A token resolves only inside this dated, hashed report."""
    expected = report_name(day)
    tokens, contracts, futures, spots = {}, set(), set(), set()
    book = defaultdict(lambda: defaultdict(set))
    zero = defaultdict(int)
    with ZipFile(BytesIO(raw)) as zipped:
        if zipped.namelist() != [expected] or zipped.getinfo(expected).file_size > 64_000_000:
            raise ValueError("Unexpected derivatives report member")
        with zipped.open(expected) as stream, TextIOWrapper(stream, encoding="utf-8-sig") as text:
            rows = csv.reader(text, strict=True)
            if next(rows, None) != HEADER:
                raise ValueError("Unexpected derivatives report schema")
            for fields in rows:
                if len(fields) != len(HEADER):
                    raise ValueError("Malformed report row")
                if fields[7] != "NIFTY":
                    continue
                row = dict(zip(HEADER, fields))
                if (fields[:4] != [str(day), str(day), "FO", "NSE"] or row["SsnId"] != "F1"
                        or row["XpryDt"] != row["FininstrmActlXpryDt"]):
                    raise ValueError("Unexpected session, source or expiry")
                expiry = date.fromisoformat(row["FininstrmActlXpryDt"])
                token, lot = quantity(row["FinInstrmId"]), quantity(row["NewBrdLotQty"])
                side, strike, kind = row["OptnTp"], row["StrkPric"], row["FinInstrmTp"]
                opening, high, low, close, spot = (amount(row[f]) for f in
                    ("OpnPric", "HghPric", "LwPric", "ClsPric", "UndrlygPric"))
                volume = quantity(row["TtlTradgVol"])
                oi, delta = quantity(row["OpnIntrst"]), quantity(row["ChngInOpnIntrst"], signed=True)
                if (not token or not lot or oi < delta or close <= 0 or spot <= 0
                        or (volume and not (0 < low <= min(opening, close) <= max(opening, close) <= high))):
                    raise ValueError("Invalid identity, OI or OHLCV")
                spots.add(spot)
                if kind == "IDO" and side in ("CE", "PE") and amount(strike) > 0:
                    strike = format(amount(strike).normalize(), "f")
                    book[expiry][strike].add(side)
                    zero[expiry] += volume == 0
                elif kind == "IDF" and not side and not strike:
                    futures.add(expiry)
                else:
                    raise ValueError("Unexpected NIFTY contract terms")
                contract = (str(expiry), strike, side)
                if token in tokens or contract in contracts:
                    raise ValueError("Ambiguous dated contract")
                tokens[token] = (*contract, lot)
                contracts.add(contract)
    if len(spots) != 1:
        raise ValueError("Missing or inconsistent underlying")
    expiries = []
    for maturity, strikes in sorted(book.items()):
        sides = list(strikes.values())
        pairs = sum(len(s) == 2 for s in sides)
        expiries.append(Expiry(expiry=maturity, calls=sum("CE" in s for s in sides),
                               puts=sum("PE" in s for s in sides), pairs=pairs,
                               one_sided=len(sides) - pairs, zero_volume=zero[maturity]))
    return Report(session=day, received=received, archive=digest(raw),
                  identity_map=digest(sorted(tokens.items())), expiries=tuple(expiries),
                  futures=tuple(sorted(futures))), tokens
