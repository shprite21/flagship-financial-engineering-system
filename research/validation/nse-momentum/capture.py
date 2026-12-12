"""Capture the fixed cohort's Yahoo daily responses, then reconstruct the research panel offline."""
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import csv
import io
import json
from pathlib import Path
import sys
import time
from zoneinfo import ZoneInfo

import pandas as pd
import numpy as np
import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "apps/engine"))
from data.research_source import OHLCVHistory, load_research_bundle
from evidence.storage import atomic_json


def file_hash(data):
    return sha256(data).hexdigest()


def benchmark_source(folder, day, *, fetch=False):
    stamp = pd.Timestamp(day).strftime("%d%m%Y")
    name = f"sec_bhavdata_full_{stamp}.csv"
    url = "https://archives.nseindia.com/products/content/"+name
    receipt = folder / (stamp+".bhavcopy.json")
    if fetch and not receipt.exists():
        response = requests.get(url,timeout=(5,30))
        response.raise_for_status()
        data = response.content
        (folder/name).write_bytes(data)
        atomic_json(receipt,dict(url=url,file=name,sha256=file_hash(data),
                                 received_at=datetime.now(timezone.utc).isoformat()))
    entry = json.loads(receipt.read_bytes())
    data = (folder/name).read_bytes()
    if entry["url"] != url or entry["file"] != name or file_hash(data) != entry["sha256"]:
        raise ValueError("Exchange closing-file identity differs from the capture")
    rows = csv.DictReader(io.StringIO(data.decode("utf-8-sig")), skipinitialspace=True)
    rows = [r for r in rows if r["SYMBOL"].strip()=="NIFTYBEES" and r["SERIES"].strip()=="EQ"]
    if len(rows)!=1 or pd.Timestamp(rows[0]["DATE1"].strip()).date()!=date.fromisoformat(day):
        raise ValueError("Missing or ambiguous benchmark identity in exchange file")
    values = [float(rows[0][k]) for k in ("OPEN_PRICE","HIGH_PRICE","LOW_PRICE","CLOSE_PRICE","TTL_TRD_QNTY")]
    return values,entry


BENCHMARK_CHECK_DATES = ("2025-10-23","2025-10-24","2025-10-27")


def capture(folder):
    """Complete all source receipts before exposing a panel."""
    folder.mkdir(parents=True, exist_ok=True)
    protocol_bytes = (HERE / "protocol.json").read_bytes()
    protocol = json.loads(protocol_bytes)
    ist = ZoneInfo("Asia/Kolkata")
    def midnight(day):
        return int(datetime.combine(day, datetime.min.time(), ist).timestamp())
    params = dict(period1=midnight(date.fromisoformat(protocol["start"])),
                  period2=midnight(date.fromisoformat(protocol["end"])+timedelta(days=1)),
                  interval="1d", events="div,splits", includeAdjustedClose="true")
    files = {}
    for symbol in [*protocol["selection_isins_as_of_formation"], protocol["benchmark"]]:
        receipt_path = folder / (symbol+".receipt.json")
        if receipt_path.exists():
            entry = json.loads(receipt_path.read_bytes())
            if entry["params"] != params or file_hash((folder / entry["file"]).read_bytes()) != entry["sha256"]:
                raise ValueError("Prior source identity or requested interval differs")
        else:
            url = "https://query1.finance.yahoo.com/v8/finance/chart/"+symbol
            response = requests.get(url, params=params, timeout=(5,30),
                                    headers={"User-Agent":"FES personal historical research"})
            response.raise_for_status()
            data = response.content
            if len(data)>2_000_000 or response.json()["chart"]["error"]:
                raise ValueError(f"Invalid historical response for {symbol}")
            key = file_hash(data)
            filename = key+".json"
            (folder / filename).write_bytes(data)
            entry = dict(url=url, params=params, file=filename, sha256=key,
                         received_at=datetime.now(timezone.utc).isoformat())
            atomic_json(receipt_path, entry)
            time.sleep(.5)
        files[symbol] = entry
    manifest = dict(protocol_sha256=file_hash(protocol_bytes), files=files)
    target = folder / "manifest.json"
    if target.exists() and json.loads(target.read_bytes()) != manifest:
        raise ValueError("Refusing to replace a different completed archive")
    atomic_json(target,manifest)
    for day in BENCHMARK_CHECK_DATES:
        benchmark_source(folder,day,fetch=True)
    return manifest


def load(folder):
    p = json.loads((HERE / "protocol.json").read_bytes())
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if manifest["protocol_sha256"] != file_hash((HERE / "protocol.json").read_bytes()):
        raise ValueError("The frozen panel belongs to another protocol")
    sessions, actions, exchange_sources = {}, {}, {}
    def one(symbol, _period):
        entry = manifest["files"][symbol]
        content = (folder / entry["file"]).read_bytes()
        if file_hash(content) != entry["sha256"]:
            raise ValueError("Historical response checksum mismatch")
        series = json.loads(content)["chart"]["result"][0]
        meta = series["meta"]
        if (meta["symbol"],meta["exchangeName"],meta["currency"]) != (symbol,"NSI","INR"):
            raise ValueError(f"Unexpected market identity for {symbol}")
        q = series["indicators"]["quote"][0]
        dates = pd.to_datetime(series["timestamp"],unit="s",utc=True).tz_convert("Asia/Kolkata").tz_localize(None).normalize()
        if dates.has_duplicates or not dates.is_monotonic_increasing or str(dates.min().date())<p["start"] or str(dates.max().date())>p["end"]:
            raise ValueError(f"{symbol} has invalid session coverage")
        frame = pd.DataFrame({k.title():q[k] for k in ("open","high","low","close","volume")},index=dates)
        adjusted = pd.Series(series["indicators"]["adjclose"][0]["adjclose"],index=dates)
        if symbol == p["benchmark"]:
            # The archived ETF had one wholly absent observation. Use the exchange's original
            # OHLCV only after checking identity, units and both neighboring closes and volumes.
            prev, missing, following = BENCHMARK_CHECK_DATES
            columns = ["Open","High","Low","Close","Volume"]
            if not frame.loc[missing,columns].isna().all() or pd.notna(adjusted.loc[missing]):
                raise ValueError("Unexpected benchmark gap. Review the archived source and quality amendment.")
            for day in (prev,following,missing):
                values,exchange_sources[day] = benchmark_source(folder,day)
                if day != missing:
                    if (abs(frame.loc[day,"Close"]-values[3])>.005 or frame.loc[day,"Volume"]!=values[4]
                            or not np.isclose(adjusted.loc[day],frame.loc[day,"Close"],rtol=0,atol=1e-8)):
                        raise ValueError("Exchange and vendor benchmark units or observations disagree")
                else:
                    if series.get("events"):
                        raise ValueError("ETF corporate actions require an explicit adjustment review")
                    frame.loc[day,columns] = values
                    adjusted.loc[day] = values[3]
            if dates[list(dates).index(pd.Timestamp(prev))+1:list(dates).index(pd.Timestamp(following))].tolist()!=[pd.Timestamp(missing)]:
                raise ValueError("Benchmark comparison dates no longer bracket the missing session")
        factor = adjusted / frame["Close"]
        frame[["Open","High","Low","Close"]] = frame[["Open","High","Low","Close"]].mul(factor,axis=0)
        sessions[symbol] = dates
        actions[symbol] = {kind:len(events) for kind,events in series.get("events",{}).items()}
        return OHLCVHistory(frame,meta["currency"],meta["instrumentType"])
    symbols=list(p["selection_isins_as_of_formation"])
    bundle=load_research_bundle(symbols,p["benchmark"],"5y",loader=one,source="yahoo")
    if any(not index.equals(sessions[p["benchmark"]]) for index in sessions.values()):
        raise ValueError("At least one security has a different observed session calendar")
    bundle.metadata.update(manifest_sha256=file_hash((folder/"manifest.json").read_bytes()),
        retrieved_at=max(r["received_at"] for r in manifest["files"].values()),source_hashes={s:r["sha256"] for s,r in manifest["files"].items()},
        adjustment="OHLC × vendor adjusted close / reported close. Retrospective dividend and split adjustments.",
        source_action_counts=actions, formation_isins=p["selection_isins_as_of_formation"],selection_source=p["selection_source"],
        selection=p["selection"], benchmark_exchange_receipts=exchange_sources,
        integrity="Partially verified: dated cohort, retrospective price basis and vendor-observed calendar.")
    return bundle


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    args=parser.parse_args()
    capture(args.folder)
    bundle=load(args.folder)
    print(f"Verified {len(bundle.ohlcv)} equities and benchmark across {len(bundle.benchmark)} observed sessions.")
