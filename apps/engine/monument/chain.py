"""Single-cutoff quality, inversion and OI aggregation. No account or routing access."""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from data.index_chain import Capture, Digest, Instant, Instrument, Quote, Record, Reference
from qresearch.index_options import Inversion, invert

MAX_AGE_MS = 3000


class Leg(Record):
    instrument: Instrument
    quote: Quote | None
    age_ms: float | None
    reasons: tuple[str, ...]
    moneyness: Literal["ITM", "OTM", "ATM"] | None
    oi_change: int | None
    spread: float | None
    mid: float | None
    bid_fit: Inversion | None
    mid_fit: Inversion | None
    ask_fit: Inversion | None


class Chain(Record):
    cutoff: Instant
    expiry: Instant
    future_expiry: Instant
    cycle: Literal["weekly", "monthly"]
    scenario: Literal["fresh", "stale", "partial", "crossed", "recovered"]
    underlying: Literal["NIFTY50"]
    provider: Literal["synthetic-v1"]
    rights: Literal["synthetic-local-export"]
    source_sha256: Digest
    input_sha256: Digest
    spot: Reference
    future: Reference
    vix: Reference
    rate: float
    dividend: float
    basis: float | None
    atm: float | None
    years: float
    pcr: float | None
    pcr_reason: str | None
    expected: int
    received: int
    usable: int
    watermark: int
    max_age_ms: int
    analysis_ready: bool
    execution: Literal["disabled"]
    reasons: tuple[str, ...]
    legs: tuple[Leg, ...]


def age(cutoff: datetime, event: datetime) -> float:
    return (cutoff - event).total_seconds() * 1000


def quality(instrument: Instrument, quote: Quote | None, age_ms: float | None):
    if quote is None:
        return ["missing_quote"]
    reasons = []
    if age_ms > MAX_AGE_MS:
        reasons.append("stale_quote")
    if quote.bid is None or quote.ask is None:
        reasons.append("incomplete_book")
    elif quote.bid > quote.ask:
        reasons.append("crossed_book")
    elif quote.bid == quote.ask:
        reasons.append("locked_book")
    if not quote.bid_size or not quote.ask_size:
        reasons.append("missing_liquidity")
    if any(Decimal(str(value)) % Decimal(str(instrument.tick))
           for value in (quote.bid, quote.ask, quote.last) if value is not None):
        reasons.append("off_tick")
    if quote.oi is None or quote.volume is None:
        reasons.append("missing_activity")
    return reasons


def analyze(capture: Capture, source_sha256: str, input_sha256: str) -> Chain:
    cutoff = capture.cutoff
    years = (capture.expiry - cutoff).total_seconds() / (365 * 86400)
    spot = capture.spot.value
    quotes = {q.symbol: q for q in capture.quotes}
    issues = {f"stale_{key}" for key in ("spot", "future", "vix")
              if age(cutoff, getattr(capture, key).event) > MAX_AGE_MS}
    atm = None if "stale_spot" in issues else min(
        (c.strike for c in capture.contracts), key=lambda k: (abs(k - spot), k))
    legs = []
    oi = {"CE": 0, "PE": 0}
    complete_oi = True
    for item in sorted(capture.contracts, key=lambda c: (c.strike, c.side)):
        q = quotes.get(item.symbol)
        age_ms = age(cutoff, q.event) if q else None
        reasons = quality(item, q, age_ms)
        money = None
        if atm is None:
            reasons.append("stale_spot")
        else:
            itm = spot > item.strike if item.side == "CE" else spot < item.strike
            money = "ATM" if item.strike == spot else "ITM" if itm else "OTM"
        change = mid = spread = bid_fit = mid_fit = ask_fit = None
        if not reasons:
            oi[item.side] += q.oi
            if q.prior_oi is not None:
                change = q.oi - q.prior_oi
            mid = (q.ask + q.bid) / 2
            spread = q.ask - q.bid
            bid_fit, mid_fit, ask_fit = (
                invert(price, spot, item.strike, years, capture.rate, capture.dividend, item.side)
                for price in (q.bid, mid, q.ask))
            for label, fit in (("bid", bid_fit), ("mid", mid_fit), ("ask", ask_fit)):
                if fit.status != "ok":
                    reasons.append(f"{label}_iv_{fit.status}")
        else:
            complete_oi = False
        issues.update(reasons)
        legs.append(Leg(instrument=item, quote=q, age_ms=age_ms, reasons=tuple(reasons),
                        moneyness=money, oi_change=change, mid=mid, spread=spread,
                        bid_fit=bid_fit, mid_fit=mid_fit, ask_fit=ask_fit))
    pcr_reason = "incomplete_chain" if not complete_oi else "zero_call_oi" if not oi["CE"] else None
    if pcr_reason:
        issues.add(pcr_reason)
    return Chain(
        cutoff=cutoff, expiry=capture.expiry, future_expiry=capture.future_expiry,
        underlying=capture.underlying, provider=capture.provider, rights=capture.rights,
        cycle=capture.cycle, scenario=capture.scenario, input_sha256=input_sha256,
        source_sha256=source_sha256, rate=capture.rate, dividend=capture.dividend,
        spot=capture.spot, future=capture.future, vix=capture.vix,
        basis=None if {"stale_spot", "stale_future"} & issues else capture.future.value - spot,
        atm=atm, years=years, pcr=None if pcr_reason else oi["PE"] / oi["CE"],
        pcr_reason=pcr_reason, expected=len(legs), received=len(quotes),
        usable=sum(not leg.reasons for leg in legs), max_age_ms=MAX_AGE_MS,
        watermark=max(x.sequence for x in (capture.spot, capture.vix, capture.future, *capture.quotes)),
        analysis_ready=not issues, execution="disabled", reasons=tuple(sorted(issues)),
        legs=tuple(legs),
    )
