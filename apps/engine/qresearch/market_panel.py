"""Normalize frozen source quotations to dated, single-currency research levels."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, timezone
import io
import math
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from evidence.storage import digest
from .history import package, validate_history
from .membership import MembershipBook, MembershipEvent


Symbol = Annotated[str, Field(pattern=r"^[A-Za-z0-9.^=_-]{1,30}$")]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
DataMode = Literal["historical", "delayed_snapshot", "synthetic", "simulated"]
AssetKind = Literal["equity", "etf", "index", "fx", "commodity_spot", "commodity_index",
                    "crypto", "bond_price_index", "fund_nav"]
QUOTE_COLUMNS = ["session", "observed_at", "available_at", "close", "split_ratio", "cash_dividend"]
UTC = timezone.utc


class PanelInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class SeriesTerms(PanelInput):
    instrument_id: ShortText
    asset_kind: AssetKind
    currency: Currency
    fx_base: Currency | None = None
    calendar: ShortText
    basis: Literal["raw_actions", "price_only", "adjusted_total_return", "total_return_index"]
    mode: DataMode

    @model_validator(mode="after")
    def check_units(self):
        if self.asset_kind == "fx":
            if self.fx_base is None or self.fx_base == self.currency or self.basis != "price_only":
                raise ValueError("FX needs a distinct fx_base and its spot quote currency on a price_only basis")
        elif self.fx_base is not None:
            raise ValueError("Only FX quotes can declare fx_base")
        if self.basis == "raw_actions" and self.asset_kind not in {"equity", "etf", "fund_nav"}:
            raise ValueError("Raw distributions and splits are supported for equity, ETF and fund units")
        return self


class SourceSeries(PanelInput):
    provider: ShortText
    terms: SeriesTerms
    source_note: str = Field(min_length=15, max_length=500)
    source_url: str = Field("", max_length=512)
    capture_at: str = Field(min_length=10, max_length=40)
    csv: str = Field(max_length=2_000_000)

    @model_validator(mode="after")
    def clean_attribution(self):
        if len(self.source_note.strip()) < 15:
            raise ValueError("Describe the data source, units and coverage")
        if self.source_url:
            url = urlsplit(self.source_url)
            if (url.scheme != "https" or not url.hostname or url.username or url.password
                    or url.query or url.fragment):
                raise ValueError("Use a public HTTPS attribution URL without credentials, query or fragment")
        return self


class InstrumentSeries(PanelInput):
    symbol: Symbol
    providers: list[SourceSeries] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def compatible_sources(self):
        labels = [s.provider.casefold() for s in self.providers]
        if len(set(labels)) != len(labels):
            raise ValueError("Each provider candidate must have a distinct name")
        first = self.providers[0].terms
        if any(source.terms != first for source in self.providers[1:]):
            raise ValueError("Fallback series must have identical instrument, type, units, calendar, basis and mode")
        return self


class MarketPanelConfig(PanelInput):
    name: ShortText = "Normalized market history"
    currency: Currency = "USD"
    calendar_note: str = Field("", max_length=500)
    grid_csv: str = Field("", max_length=350_000, description="Ordered session,decision_at CSV")
    assets: list[Symbol] = Field(default_factory=list, max_length=12)
    instruments: list[InstrumentSeries] = Field(default_factory=list, max_length=24)
    fx_rates: dict[Currency, Symbol] = Field(default_factory=dict, max_length=12)
    view: Literal["session_as_of", "as_of_capture"] = "session_as_of"
    as_of_utc: str = Field("", max_length=40, description="Common vintage cutoff required for as_of_capture")
    fallback: Literal["disabled", "complete_series"] = "disabled"
    membership_events: list[MembershipEvent] = Field(default_factory=list, max_length=2000)


def _instant(raw: str) -> datetime:
    try:
        if not isinstance(raw, str) or not 16 <= len(raw) <= 40:
            raise ValueError
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if value.utcoffset() is None:
            raise ValueError
        return value.astimezone(UTC)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Supply an ISO timestamp including Z or an explicit UTC offset") from exc


def _session(raw: str) -> str:
    if len(raw) != 10 or date.fromisoformat(raw).isoformat() != raw:
        raise ValueError("Use ISO YYYY-MM-DD session labels")
    return raw


def _time_text(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _rows(raw, columns):
    try:
        reader = csv.reader(io.StringIO(raw.removeprefix("\ufeff")), strict=True)
        if next(reader, None) != columns:
            raise ValueError("Expected CSV columns " + ",".join(columns))
        for row in reader:
            if len(row) != len(columns):
                raise ValueError("CSV row has a different number of fields than its header")
            yield row
    except csv.Error as exc:
        raise ValueError("Malformed CSV input") from exc


def _grid(raw, now):
    grid = {}
    previous_day, previous_time = "", None
    for day, timestamp in _rows(raw, ["session", "decision_at"]):
        day, cutoff = _session(day), _instant(timestamp)
        if (day <= previous_day or (previous_time and cutoff <= previous_time) or cutoff > now
                or abs((cutoff.date() - date.fromisoformat(day)).days) > 1):
            raise ValueError("Grid labels and decision times must increase and describe completed, dated sessions")
        grid[day] = cutoff
        previous_day, previous_time = day, cutoff
    if not 40 <= len(grid) <= 5000:
        raise ValueError("Supply 40–5,000 grid sessions")
    return grid


@dataclass(frozen=True)
class Quote:
    observed: datetime
    available: datetime
    close: float
    split: float
    dividend: float


def _select(source, grid, vintage, now, cancel):
    capture = _instant(source.capture_at)
    if capture > now:
        raise ValueError("A source capture cannot lie in the future")
    if vintage is not None and capture < vintage:
        raise ValueError("The common vintage cutoff must be covered by each source capture")
    first, last = next(iter(grid)), next(reversed(grid))
    revisions, chosen = set(), {}
    close_times = {}
    count = 0
    for day, observed, available, close, split, dividend in _rows(source.csv, QUOTE_COLUMNS):
        if count % 512 == 0 and cancel():
            raise InterruptedError()
        count += 1
        if count > 15000:
            raise ValueError("Limit each candidate to 15,000 vintage rows")
        day = _session(day)
        q = Quote(_instant(observed), _instant(available), float(close), float(split), float(dividend))
        if not all(math.isfinite(v) for v in (q.close, q.split, q.dividend)) or min(q.close,q.split) <= 0 or q.dividend < 0:
            raise ValueError("Quotes and split ratios must be positive finite numbers, dividends finite and nonnegative")
        if q.available < q.observed or q.available > capture or abs((q.observed.date()-date.fromisoformat(day)).days) > 1:
            raise ValueError("Observation, availability, session and capture timestamps are inconsistent")
        if (day, q.available) in revisions or (day in close_times and close_times[day] != q.observed):
            raise ValueError("Revisions need distinct availability instants and the same observation close")
        close_times[day] = q.observed
        revisions.add((day,q.available))
        if source.terms.basis != "raw_actions" and (q.split != 1 or q.dividend != 0):
            raise ValueError("Separate corporate actions require raw_actions. Applying actions to other levels would double-count or change their basis")
        if day not in grid:
            if first < day < last and (q.split != 1 or q.dividend != 0):
                raise ValueError("The requested grid omits a corporate-action session. Expand the grid or supply a total-return series")
            continue
        cutoff = grid[day] if vintage is None else vintage
        if q.observed <= grid[day] and q.available <= cutoff:
            if day not in chosen or q.available > chosen[day].available:
                chosen[day] = q
    holes = [day for day in grid if day not in chosen]
    return chosen, dict(provider=source.provider, source_url=source.source_url,
                        source_note=source.source_note, capture_at=_time_text(capture),
                        csv_sha256=digest(source.csv.encode()), input_rows=count,
                        revision_rows=count-len(close_times), unavailable_sessions=len(holes),
                        first_unavailable=holes[0] if holes else None)


def _levels(quotes, basis):
    if basis != "raw_actions":
        return [q.close for q in quotes]
    # Start with one unit at the first close. A distribution on that initial
    # ex-date belongs to the previous holder. Later dividends are per new unit.
    units = 1.
    levels = [quotes[0].close]
    for q in quotes[1:]:
        units *= q.split * (1 + q.dividend/q.close)
        levels.append(units*q.close)
    return levels


def normalize_panel(config: MarketPanelConfig, cancel=lambda: False, progress=lambda *_: None):
    """Produce an existing quant_dataset shape from supplied, versioned source bytes."""
    if len(config.calendar_note.strip()) < 15:
        raise ValueError("Document the calendar source, timezone and intended common sessions")
    if len(config.grid_csv) + sum(len(s.csv) for x in config.instruments for s in x.providers) > 3_000_000:
        raise ValueError("Limit the combined CSV payload to 3,000,000 characters")
    now = datetime.now(UTC)
    grid = _grid(config.grid_csv, now)
    days = list(grid)
    if bool(config.as_of_utc) != (config.view == "as_of_capture"):
        raise ValueError("Supply as_of_utc only for an as_of_capture view")
    vintage = _instant(config.as_of_utc) if config.as_of_utc else None
    if vintage is not None and not grid[days[-1]] <= vintage <= now:
        raise ValueError("The capture cutoff must follow the last decision and be no later than now")
    instruments = {x.symbol:x for x in config.instruments}
    assets = config.assets
    if (len(instruments) != len(config.instruments) or not assets or len(set(assets)) != len(assets)
            or "date" in instruments or any(a not in instruments for a in assets)):
        raise ValueError("Select distinct assets from uniquely labeled instruments")
    terms = {symbol:item.providers[0].terms for symbol,item in instruments.items()}
    if len({t.instrument_id for t in terms.values()}) != len(terms):
        raise ValueError("Duplicate canonical instrument IDs under different symbols")
    fx_currencies = {terms[a].currency for a in assets if terms[a].currency != config.currency}
    if set(config.fx_rates) != fx_currencies or set(instruments) != set(assets) | set(config.fx_rates.values()):
        raise ValueError("Supply exactly the assets and required FX conversion legs")
    modes = {t.mode for t in terms.values()}
    if len(modes) != 1:
        raise ValueError("Assets and currency conversions must be in the same declared data mode")
    mode = modes.pop()
    for currency, symbol in config.fx_rates.items():
        t = terms[symbol]
        if t.asset_kind != "fx" or {t.currency,t.fx_base} != {currency,config.currency}:
            raise ValueError("FX conversion requires an explicitly oriented pair between quote and panel currency")
    sources, marks, local = {}, {}, {}
    decision_limits, share_limits = [], []
    if vintage is not None:
        decision_limits.append("Snapshot revisions are evaluated at the common vintage cutoff")
    if any(t.basis == "adjusted_total_return" for t in terms.values()) and vintage is None:
        raise ValueError("Back-adjusted prices require an as_of_capture view. Combining independently adjusted daily vintages can create a false split return")
    for index, (symbol, item) in enumerate(instruments.items()):
        if cancel():
            raise InterruptedError()
        attempted = []
        if config.fallback == "disabled" and len(item.providers) > 1:
            raise ValueError("Enable complete_series fallback explicitly before supplying alternate providers")
        for source in item.providers:
            selected, receipt = _select(source, grid, vintage, now, cancel)
            attempted.append(receipt)
            if not receipt["unavailable_sessions"]:
                break
        else:
            raise ValueError(f"{symbol} has no complete eligible source. Last source lacks {receipt['unavailable_sessions']} sessions starting {receipt['first_unavailable']}")
        if len(attempted) > 1:
            decision_limits.append(f"{symbol} provider selection used completeness over the full evaluation window")
        quotes = [selected[day] for day in days]
        if any(a.observed >= b.observed for a,b in zip(quotes,quotes[1:])):
            raise ValueError(f"{symbol} closing instants do not increase")
        if any(grid[days[i-1]] >= quotes[i].observed for i in range(1,len(days))):
            decision_limits.append(f"{symbol} has a closing mark at or before the preceding decision")
        marks[symbol] = quotes
        local[symbol] = _levels(quotes, terms[symbol].basis)
        sources[symbol] = dict(terms=terms[symbol].model_dump(), selected=source.provider,
                               declared_order=[s.provider for s in item.providers], attempts=attempted,
                               first_observed_at=_time_text(quotes[0].observed),
                               last_observed_at=_time_text(quotes[-1].observed),
                               last_available_at=_time_text(quotes[-1].available),
                               seconds_since_last_mark_at_capture=(_instant(source.capture_at)-quotes[-1].observed).total_seconds())
        if symbol in assets:
            t = terms[symbol]
            if t.asset_kind not in {"equity","etf"}:
                share_limits.append(f"{symbol} is a {t.asset_kind}")
            if t.currency != config.currency:
                share_limits.append(f"{symbol} uses currency conversion")
            if t.basis not in {"price_only","raw_actions"} or any(q.split != 1 or q.dividend != 0 for q in quotes[1:]):
                share_limits.append(f"{symbol} has return-index or adjusted research units")
            if t.basis == "price_only":
                share_limits.append(f"{symbol} price-only series lacks separately attested split and payout coverage")
        progress(index+1, len(instruments))
    asynchronous = any(len({quotes[i].observed for quotes in marks.values()}) > 1 for i in range(len(days)))
    if asynchronous:
        share_limits.append("Input legs have asynchronous closing marks")
    if decision_limits:
        share_limits.append("Source selection or quote timing is retrospective")
    rows = []
    for i, day in enumerate(days):
        if i % 128 == 0 and cancel():
            raise InterruptedError()
        row = {"date": day}
        for symbol in assets:
            currency = terms[symbol].currency
            value = local[symbol][i]
            if currency != config.currency:
                fx = config.fx_rates[currency]
                spot = local[fx][i]
                value = value*spot if terms[fx].fx_base == currency else value/spot
            if not math.isfinite(value) or value <= 0:
                raise ValueError("Normalized level overflowed or underflowed. Review units and actions")
            row[symbol] = value
        rows.append(row)
    synthetic = mode in {"synthetic","simulated"}
    source = dict(kind="Normalized supplied market observations", synthetic=synthetic, data_mode=mode,
                  view=config.view, vintage_cutoff=config.as_of_utc or None, instruments=sources,
                  currency=config.currency, fx_rates=config.fx_rates, calendar_note=config.calendar_note,
                  grid_sha256=digest(config.grid_csv.encode()), asynchronous_closes=asynchronous,
                  decision_time_eligible=not decision_limits, decision_time_limits=decision_limits,
                  share_execution_eligible=not share_limits, share_execution_limits=share_limits)
    result = package(f"{mode.upper()} · {config.name}", validate_history(rows,assets), assets, config.currency, source,
                     ["Imported session calendars, security identity, vintage times and corporate-action completeness are source attestations.",
                      "Raw cash distributions buy additional units at the ex-date close. Spot and price-only indices omit carry and financing.",
                      "FX conversion multiplies local value by base-currency units per local-currency unit. Different closing times can distort measured covariance.",
                      *decision_limits,*share_limits])
    result["results"]["History"]["availability"] = [
        dict(date=day, decision_at=_time_text(grid[day]),
             closes={s:_time_text(q[i].observed) for s,q in marks.items()},
             available={s:_time_text(q[i].available) for s,q in marks.items()})
        for i,day in enumerate(days)]
    if config.membership_events:
        ids = [terms[s].instrument_id for s in assets]
        if len(days) * len(config.membership_events) > 1_000_000:
            raise ValueError("Reduce the membership archive or decision calendar for this study")
        book = MembershipBook(config.membership_events, ids)
        ledger = [row for cutoff in grid.values() for row in book.ledger(cutoff, cutoff)]
        source["membership_events"] = [e.model_dump(mode="json") for e in book.events]
        source["fixed_membership_eligible"] = all(r["eligible"] for r in ledger)
        result["results"]["Universe membership"] = dict(observations=ledger)
        result["limitations"].append("Membership describes only the supplied identities and source coverage.")
    return result
