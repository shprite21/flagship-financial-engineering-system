"""Read an immutable, locally captured FYERS NSE cash-equity research panel."""
from datetime import date, datetime
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from data.research_source import OHLCVHistory, load_research_bundle
from evidence.storage import Store, digest


class HistoryReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Includes the benchmark. All inputs describe ordinary cash equity or ETF series in INR.
    instruments: dict[str,str] = Field(min_length=1,max_length=31)
    sessions: list[date] = Field(min_length=22,max_length=2700)
    calendar_source: str = Field(min_length=5,max_length=500)
    instrument_source: str = Field(min_length=5,max_length=500)
    selection_note: str = Field(min_length=10,max_length=1000)
    adjustment_note: str = Field(min_length=10,max_length=1000)

    @model_validator(mode="after")
    def check(self):
        import re
        if len(set(self.instruments.values())) != len(self.instruments):
            raise ValueError("Duplicate security ID in research universe")
        if any(not re.fullmatch(r"[A-Z0-9][A-Z0-9&-]{0,29}\.NS",s) or
               not re.fullmatch(r"IN[A-Z0-9]{10}",key) for s,key in self.instruments.items()):
            raise ValueError("NSE cash-equity mapping requires FES symbols and ISINs")
        if any(a>=b for a,b in zip(self.sessions,self.sessions[1:])):
            raise ValueError("Calendar dates must be distinct and increasing")
        return self


def archive_store():
    return Store(Path(os.environ.get("Q_FLAGSHIP_DATA",Path(__file__).resolve().parents[3]/".data/flagship"))/"evidence")


def daily_batches(days):
    """Overlap one session so a missing calendar day at a request boundary is observable."""
    pos = 0
    while pos < len(days):
        batch = days[pos:pos + 200]
        if (batch[-1] - batch[0]).days >= 366:
            raise ValueError("Incomplete calendar or excessive FYERS window: each request allows 366 calendar dates")
        yield batch
        if pos + len(batch) == len(days):
            return
        pos += len(batch) - 1


def capture(reference, client, store, clock):
    import math
    ist = ZoneInfo("Asia/Kolkata")
    if reference.sessions[-1] >= clock().astimezone(ist).date():
        raise ValueError("Historical capture accepts completed dates before today in India")
    data, receipts = {}, []
    for symbol in reference.instruments:
        records = []
        for days in daily_batches(reference.sessions):
            start,end = days[0],days[-1]
            raw = client.candles(symbol,start.isoformat(),end.isoformat())
            receipts.append(dict(symbol=symbol, start=start.isoformat(),end=end.isoformat(),
                                 received_at=clock().isoformat(),candles_sha256=digest(raw)))
            labels = []
            for row in raw:
                if not isinstance(row,list) or len(row)!=6 or type(row[0]) is not int or any(
                        type(v) not in (int,float) or not math.isfinite(v) for v in row[1:]):
                    raise ValueError("Malformed FYERS candle")
                _, opening, high, low, close, volume = row
                if low<=0 or low>min(opening,close) or high<max(opening,close) or volume<0:
                    raise ValueError("Invalid FYERS OHLCV")
                labels.append(datetime.fromtimestamp(row[0],ist).date())
            if labels != days:
                raise ValueError(f"{symbol} does not match the supplied exchange calendar")
            if records and records[-1] != raw[0]:
                raise ValueError("FYERS revised a candle between requests")
            records.extend(raw[1:] if records else raw)
        data[symbol] = records
    return store.put("fyers_history",dict(name="FYERS NSE daily research archive", schema_version=1,
        reference=reference.model_dump(mode="json"), candles=data,receipts=receipts))


def load_archive(symbols, benchmark, period, archive_id, store=None):
    from data.fyers_policy import require_research_rights
    require_research_rights()
    stored = (store or archive_store()).get(archive_id,"fyers_history")
    reference = HistoryReference.model_validate(stored["reference"])
    if not set([*symbols,benchmark]).issubset(reference.instruments):
        raise ValueError("Selected securities or benchmark absent from FYERS archive")
    end = reference.sessions[-1]
    start = (pd.Timestamp(end)-pd.DateOffset(years=int(period[:-1]))).date()
    def load_one(symbol, _period):
        frame = pd.DataFrame(stored["candles"][symbol],columns=["timestamp","Open","High","Low","Close","Volume"])
        sessions = pd.to_datetime(frame.pop("timestamp"),unit="s",utc=True).dt.tz_convert("Asia/Kolkata").dt.date
        if sessions.tolist() != reference.sessions:
            raise ValueError("Archived FYERS session dates differ from the reference calendar")
        frame.index = pd.DatetimeIndex(sessions)
        return OHLCVHistory(frame.loc[str(start):],"INR","EQUITY")
    bundle = load_research_bundle(symbols,benchmark,period,loader=load_one,source="fyers")
    bundle.metadata.update(archive_id=archive_id,archive_end=end.isoformat(),calendar=reference.calendar_source,
        instrument_ids=reference.instruments,adjustment=reference.adjustment_note,selection=reference.selection_note,
        price_vintage="retrospective",first_received_at=min(r["received_at"] for r in stored["receipts"]),
        last_received_at=max(r["received_at"] for r in stored["receipts"]))
    return bundle
