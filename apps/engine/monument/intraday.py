"""Event-clock replay of one synthetic hour. The path is a scenario, never a fill or forecast."""
from datetime import datetime, timedelta
from math import exp, fsum, sqrt
from statistics import NormalDist
from typing import Literal

from pydantic import Field

from data.index_chain import Digest, Identifier, Instant, Price, Record
from evidence.storage import digest
from monument.chain import Chain
from qresearch.index_options import european

YEAR = 365 * 86400
STEP = timedelta(seconds=15)
MINUTE = timedelta(minutes=1)
STREAMS = ("spot", "future", "CE", "PE")
NORMAL = NormalDist()


class Request(Record):
    anchor: Digest
    contract: Identifier
    latency: Literal["regular", "delayed"]


class Model(Record):
    start: Instant
    expiry: Instant
    future_expiry: Instant
    strike: Price
    call: Identifier
    put: Identifier
    selected: Literal["CE", "PE"]
    spot: Price
    basis: float
    spot_vol: Price
    option_vol: Price
    rate: float
    dividend: float
    seed: Digest
    latency: Literal["regular", "delayed"]


class Mark(Record):
    value: Price
    received: Instant


class Sample(Record):
    event: Instant
    spot: Mark
    future: Mark
    CE: Mark
    PE: Mark


class Candle(Record):
    first: Price
    high: Price
    low: Price
    last: Price
    last_event: Instant
    received: Instant
    ema20: Price | None
    twap: Price | None


class Bar(Record):
    start: Instant
    end: Instant
    spot: Candle | None
    future: Candle | None
    CE: Candle | None
    PE: Candle | None


class Series(Record):
    minutes: tuple[Bar, ...] = Field(min_length=60, max_length=60)
    five: tuple[Bar, ...] = Field(min_length=12, max_length=12)


def terms(chain: Chain, request: Request) -> Model:
    chosen = next((leg.instrument for leg in chain.legs if leg.instrument.contract == request.contract), None)
    if chosen is None or not chain.analysis_ready or chain.basis is None:
        raise ValueError("Select a contract in a complete fixture")
    pair = {leg.instrument.side: leg for leg in chain.legs if leg.instrument.strike == chosen.strike}
    if set(pair) != {"CE", "PE"} or any(leg.reasons or leg.mid_fit is None or
            leg.mid_fit.status != "ok" or not leg.mid_fit.iv for leg in pair.values()):
        raise ValueError("Missing paired volatility")
    # Start on the next full five-minute grid, never inside the anchor's partial interval.
    start = chain.cutoff.replace(minute=chain.cutoff.minute // 5 * 5, second=0, microsecond=0) + 5 * MINUTE
    end = start + 60 * MINUTE
    if end >= min(chain.expiry, chain.future_expiry) or any(
        end >= min(item.instrument.last_trade, item.instrument.valid_until)
        or item.instrument.known_until is not None and end >= item.instrument.known_until for item in pair.values()
    ):
        raise ValueError("Scenario exceeds contract validity")
    return Model(start=start, expiry=chain.expiry, future_expiry=chain.future_expiry,
                 strike=chosen.strike, call=pair["CE"].instrument.contract, put=pair["PE"].instrument.contract,
                 selected=chosen.side, spot=chain.spot.value, basis=chain.basis,
                 spot_vol=chain.vix.value / 100, option_vol=fsum(leg.mid_fit.iv for leg in pair.values()) / 2,
                 rate=chain.rate, dividend=chain.dividend, latency=request.latency,
                 seed=digest(["monument-path-v1", chain.cutoff.isoformat(), chain.spot.value]))


def sample_path(model: Model) -> tuple[Sample, ...]:
    """Reproducible zero-drift GBM, decaying initial basis and matched European marks."""
    variance = model.spot_vol ** 2 * STEP.total_seconds() / YEAR
    lifetime = (model.future_expiry - model.start).total_seconds()
    level, rows = model.spot, []
    for i in range(240):
        event = model.start + i * STEP
        if i:
            uniform = (int(digest([model.seed, i])[:13], 16) + 0.5) / 2**52
            level *= exp(sqrt(variance) * NORMAL.inv_cdf(uniform) - 0.5 * variance)
        future = level + model.basis * (model.future_expiry - event).total_seconds() / lifetime
        years = (model.expiry - event).total_seconds() / YEAR
        marks = {}
        for side in ("CE", "PE"):
            option = european(level, model.strike, years, model.rate, model.option_vol,
                              side, dividend=model.dividend)
            # Last sample of minute 17 misses its close. The economic instant never changes.
            delay = 20000 if model.latency == "delayed" and side == model.selected and i == 67 else 120
            marks[side] = Mark(value=option.price, received=event + timedelta(milliseconds=delay))
        rows.append(Sample(event=event, spot=Mark(value=level, received=event + timedelta(milliseconds=40)),
                           future=Mark(value=future, received=event + timedelta(milliseconds=80)), **marks))
    return tuple(rows)


def bars(start: datetime, samples: tuple[Sample, ...], width: int) -> tuple[Bar, ...]:
    """Freeze constituent minutes as they closed. A later arrival never repairs earlier bars."""
    if width not in (1, 5) or len(samples) != 240:
        raise ValueError("Wrong path dimensions")
    for i, sample in enumerate(samples):
        if sample.event != start + i * STEP or any(getattr(sample,s).received < sample.event for s in STREAMS):
            raise ValueError("Reversed or irregular sample clocks")
    result = []
    closes = {name: [] for name in STREAMS}
    ema = {name: None for name in STREAMS}
    totals = dict.fromkeys(STREAMS, 0.0)
    count = width * 4
    for offset in range(0, len(samples), count):
        chunk = samples[offset:offset + count]
        series = {}
        for name in STREAMS:
            marks = [getattr(sample, name) for sample in chunk]
            if any(mark.received > chunk[0].event + (j // 4 + 1) * MINUTE for j, mark in enumerate(marks)):
                series[name] = ema[name] = totals[name] = None
                closes[name].clear()
                continue
            values = [mark.value for mark in marks]
            if totals[name] is not None:
                totals[name] += fsum(values)
            closes[name].append(values[-1])
            if len(closes[name]) == 20:
                ema[name] = fsum(closes[name]) / 20
            elif len(closes[name]) > 20:
                ema[name] += (values[-1] - ema[name]) * (2 / 21)
            series[name] = Candle(first=values[0], high=max(values), low=min(values), last=values[-1],
                                  last_event=chunk[-1].event, received=max(m.received for m in marks),
                                  ema20=ema[name], twap=None if totals[name] is None else totals[name] / (offset + count))
        result.append(Bar(start=chunk[0].event, end=chunk[0].event + width * MINUTE, **series))
    return tuple(result)
