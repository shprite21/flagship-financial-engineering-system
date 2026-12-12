"""Freeze official macro responses and reconstruct the information available at a decision."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

import requests
from pydantic import BaseModel, ConfigDict, Field, model_validator


PAGE_SIZE = 1000
MAX_PAGES = 12
MAX_BYTES = 2_000_000
FRED = "https://api.stlouisfed.org/fred/series/observations"
WORLD_BANK = "https://api.worldbank.org/v2/country"


def _day(raw: str) -> date:
    parsed = date.fromisoformat(raw)
    if parsed.isoformat() != raw:
        raise ValueError("Use calendar dates in YYYY-MM-DD form")
    return parsed


def _instant(raw: str) -> datetime:
    parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("A decision timestamp must include its UTC offset")
    return parsed.astimezone(timezone.utc)


def fred_cutoff(decision: datetime) -> str:
    return (decision.astimezone(ZoneInfo("America/Chicago")).date() - timedelta(days=1)).isoformat()


def visible_vintage(vintages, cutoff):
    """Intervals in a verified archive are inclusive, sorted and disjoint."""
    return next((item for item in reversed(vintages) if item[0] <= cutoff <= item[1]), None)


class MacroConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_default=True)
    provider: Literal["world_bank", "fred"] = "world_bank"
    series: str = Field("", max_length=60, description="Blank uses India CPI inflation for World Bank or CPIAUCSL for FRED")
    country: str = Field("IND", pattern=r"^[A-Z]{3}$")
    start: str = "2015-01-01"
    end: str = "2024-12-31"
    decision_utc: str = Field("", max_length=40, description="Default is the timestamp of the completed capture")
    snapshot_id: str = Field("", pattern=r"^(|[a-f0-9]{64})$")

    @model_validator(mode="after")
    def valid_request(self):
        if self.series and not re.fullmatch(r"[A-Za-z0-9_.-]+", self.series):
            raise ValueError("Use the provider's series identifier")
        if _day(self.start) > _day(self.end):
            raise ValueError("Start must precede end")
        if self.decision_utc:
            _instant(self.decision_utc)
        return self

    def identity(self):
        series = self.series or ("CPIAUCSL" if self.provider == "fred" else "FP.CPI.TOTL.ZG")
        return dict(provider=self.provider, series=series, country=self.country if self.provider == "world_bank" else None,
                    start=self.start, end=self.end)


def _sha(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _download(url, params, cancel, key):
    # FRED v1 requires its API key as a query parameter. Never include a request
    # URL, provider error body, or Requests exception text in the job or archive.
    for attempt in range(2):
        if cancel():
            raise InterruptedError()
        try:
            with requests.get(url, params=params, timeout=(5, 15), allow_redirects=False, stream=True) as response:
                if response.status_code == 429:
                    delay = response.headers.get("Retry-After", "1")
                    if attempt or not delay.isdigit() or int(delay) > 2:
                        raise ValueError("Macro provider rate limit reached. Retry the capture later")
                    time.sleep(int(delay))
                    continue
                if response.status_code != 200:
                    raise ValueError(f"Macro provider returned HTTP {response.status_code}")
                body = bytearray()
                for chunk in response.iter_content(64_000):
                    if cancel():
                        raise InterruptedError()
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        raise ValueError("Macro response is too large. Reduce the observation window")
                if key and key.encode() in body:
                    raise ValueError("Provider response cannot be archived")
                return body.decode("utf-8")
        except requests.RequestException:
            raise ValueError("Macro provider connection failed. Retry with the same provider") from None
    raise ValueError("Macro provider rate limit reached")


def _page(payload, provider, index):
    if provider == "fred":
        total = int(payload["count"])
        if int(payload["offset"]) != index*PAGE_SIZE or int(payload["limit"]) != PAGE_SIZE:
            raise ValueError("Unexpected FRED pagination")
        rows = payload["observations"]
    else:
        if not isinstance(payload, list) or len(payload) != 2:
            raise ValueError("World Bank returned an incomplete response")
        meta, rows = payload
        total = int(meta["total"])
        if int(meta["page"]) != index+1 or int(meta["per_page"]) != PAGE_SIZE:
            raise ValueError("Unexpected World Bank pagination")
        if int(meta["pages"]) != math.ceil(total/PAGE_SIZE):
            raise ValueError("World Bank page count does not match total")
    if not 0 <= total <= PAGE_SIZE*MAX_PAGES:
        raise ValueError("Too many macro observations. Narrow the date window")
    if not isinstance(rows, list) or len(rows) != min(PAGE_SIZE, max(0, total-index*PAGE_SIZE)):
        raise ValueError("Macro provider page is incomplete")
    return total, rows


def _capture(c, cancel, progress):
    identity = c.identity()
    key = os.environ.get("FRED_API_KEY", "") if c.provider == "fred" else ""
    if c.provider == "fred":
        if not key:
            raise ValueError("FRED capture requires the server-side FRED_API_KEY")
        url = FRED
        params = dict(series_id=identity["series"], api_key=key, file_type="json", units="lin",
                      observation_start=c.start, observation_end=c.end, limit=PAGE_SIZE,
                      realtime_start="1776-07-04", realtime_end="9999-12-31", output_type=1)
    else:
        url = f"{WORLD_BANK}/{c.country}/indicator/{identity['series']}"
        params = dict(format="json", date=f"{c.start[:4]}:{c.end[:4]}", per_page=PAGE_SIZE, source=2)
    pages = []
    total_bytes = 0
    for i in range(MAX_PAGES):
        if c.provider == "fred":
            params["offset"] = i*PAGE_SIZE
        else:
            params["page"] = i+1
        raw = _download(url, params, cancel, key)
        total_bytes += len(raw.encode())
        if total_bytes > MAX_BYTES:
            raise ValueError("Macro archive exceeds two megabytes. Narrow the observation window")
        total, _ = _page(json.loads(raw), c.provider, i)
        if not pages:
            expected_total = total
        if total != expected_total:
            raise ValueError("Macro provider changed the result during pagination. Retry the capture")
        pages.append(dict(utf8=raw, sha256=_sha(raw)))
        progress(len(pages), max(1, math.ceil(total/PAGE_SIZE)))
        if len(pages)*PAGE_SIZE >= total:
            break
    return dict(schema=1, request=identity, endpoint=url, pages=pages,
                captured_utc=datetime.now(timezone.utc).isoformat())


def _number(value):
    if value is None or value == ".":
        return None
    if isinstance(value, bool):
        raise ValueError("Invalid macro observation")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Nonfinite macro observation")
    return result


def _observations(c, source):
    if source["schema"] != 1 or source["request"] != c.identity():
        raise ValueError("Frozen macro request differs from the chosen series, country or dates")
    if not 1 <= len(source["pages"]) <= MAX_PAGES:
        raise ValueError("Invalid macro archive page count")
    values = defaultdict(list)
    count, expected_total, archive_bytes = 0, None, 0
    captured = _instant(source["captured_utc"])
    world_bank_date = captured.date().isoformat()
    updates = set()
    for index,page in enumerate(source["pages"]):
        raw = page["utf8"]
        archive_bytes += len(raw.encode())
        if archive_bytes > MAX_BYTES or _sha(raw) != page["sha256"]:
            raise ValueError("Frozen macro page failed its size or SHA-256 check")
        payload = json.loads(raw)
        total, rows = _page(payload, c.provider, index)
        if expected_total is not None and total != expected_total:
            raise ValueError("Inconsistent total in macro archive")
        expected_total = total
        count += len(rows)
        if c.provider == "world_bank":
            updates.add(str(payload[0].get("lastupdated", "")))
        for row in rows:
            if c.provider == "fred":
                period = _day(row["date"]).isoformat()
                first, last = _day(row["realtime_start"]).isoformat(), _day(row["realtime_end"]).isoformat()
                if first > last or not c.start <= period <= c.end:
                    raise ValueError("FRED returned invalid dates or a period outside the request")
            else:
                if row["indicator"]["id"] != c.identity()["series"] or row["countryiso3code"] != c.country:
                    raise ValueError("World Bank returned a different indicator or country")
                if not re.fullmatch(r"[0-9]{4}",row["date"]):
                    raise ValueError("Only annual World Bank observations are supported")
                period = _day(row["date"]+"-12-31").isoformat()
                if not c.start <= period <= c.end:
                    continue
                first, last = world_bank_date, "9999-12-31"
            values[period].append((first,last,_number(row["value"])))
    if count != expected_total or len(source["pages"]) != max(1,math.ceil(count/PAGE_SIZE)) or len(updates) > 1:
        raise ValueError("Incomplete or inconsistent macro archive")
    for vintages in values.values():
        vintages.sort(key=lambda r:r[0])
        if any(left[1] >= right[0] for left,right in zip(vintages,vintages[1:])):
            raise ValueError("Overlapping macro vintages or duplicate periods")
    return values, count


def macro_vintages(config: MacroConfig, cancel=lambda: False, progress=lambda *_: None, *, frozen_source=None):
    if cancel():
        raise InterruptedError()
    if config.snapshot_id and frozen_source is None:
        raise ValueError("The selected macro snapshot must be loaded before replay")
    source = frozen_source if frozen_source is not None else _capture(config,cancel,progress)
    values, count = _observations(config,source)
    captured = _instant(source["captured_utc"])
    decision = _instant(config.decision_utc) if config.decision_utc else captured
    if decision > captured:
        raise ValueError("Decision timestamp is later than the frozen provider snapshot")
    cutoff = fred_cutoff(decision) if config.provider == "fred" else decision.date().isoformat()
    selected = []
    for period,vintages in sorted(values.items()):
        if period > cutoff or (config.provider == "world_bank" and decision < captured):
            continue
        current = visible_vintage(vintages, cutoff)
        if current is not None:
            first, _, value = current
            selected.append(dict(period=period, value=value, vintage_start=first))
    return dict(name=f"{config.provider} · {config.identity()['series']} · macro as-of view", synthetic=False,
                source=source, decision_utc=decision.isoformat(), availability_cutoff=cutoff,
                results={"Macro observations":{"metrics":dict(archived_records=count, eligible_periods=len(selected),
                          missing_values=sum(r["value"] is None for r in selected)), "observations":selected}},
                charts=[dict(section="Macro observations",table="observations",keys=["value"],x="period",
                             label=config.identity()["series"]+" · provider units")],
                limitations=["Historical published indicator values in provider units. Missing values remain null.",
                             "FRED realtime intervals have calendar-day precision. Selection uses the last completed America/Chicago day.",
                             "World Bank WDI returns a current vintage. The entire snapshot becomes available at retrieval completion. Period labels alone do not establish release dates."])
