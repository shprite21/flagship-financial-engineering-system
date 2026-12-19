"""Frozen synthetic CE/PE quote replay. No market data, order routing or live signal."""
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from math import exp, sqrt
from pathlib import Path
from statistics import fmean
from typing import Literal

from pydantic import Field

from data.index_chain import Digest, Instant, Instrument, Quote, Record
from evidence.storage import Store, canonical, digest
from monument import forecast, forecasts, intraday, snapshots, tape
from monument.chain import quality
from qresearch.index_options import european

ISSUE = "monument_decision_issue_v1"
REVIEW = "monument_decision_review_v1"
HORIZON = timedelta(minutes=15)
MINUTE = timedelta(minutes=1)
LATENCY = timedelta(milliseconds=250)
WINDOW = timedelta(seconds=30)
RECEIPT_AGE = timedelta(seconds=3)
FEE_PAISE = 2000  # Illustrative flat fee per side per one-lot order, not statutory brokerage.
STRESS_TICKS = 1
# Paired deterministic grid, not a probability model. The IV move is hypothetical.
SCENARIOS = ((-2, -0.015), (-1, 0.), (0, -0.005), (0, 0.005), (1, 0.), (2, 0.015))
Side = Literal["CE", "PE"]


def identity():
    return digest([digest(Path(__file__).read_bytes()), tape.sources(), forecasts.identity()])


INSTALLED = identity()


class Request(Record):
    tape: Digest
    minute: int = Field(ge=1, le=44)


class Reveal(Record):
    tape: Digest


class Leg(Record):
    instrument: Instrument
    anchor_half_ticks: int = Field(ge=1)
    bid_size: int = Field(ge=0)
    ask_size: int = Field(ge=0)
    iv: float = Field(gt=0, le=10)


class Terms(Record):
    legs: tuple[Leg, Leg]
    rate: float
    dividend: float


class Candidate(Record):
    side: Side
    quote: Quote | None
    reasons: tuple[str, ...]
    scenario_pnl_inr: tuple[float, ...]
    mean_inr: float | None
    worst_inr: float | None


class Issue(Record):
    classification: Literal["synthetic-quote-replay"] = "synthetic-quote-replay"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"
    execution: Literal["disabled"] = "disabled"
    source: Digest
    minute: int
    cutoff: Instant
    horizon: Instant
    terms: Terms
    closes: tuple[forecast.Close, ...]
    prediction: forecast.Prediction
    legs: tuple[Candidate, Candidate]
    illustrative_choice: Literal["CE", "PE", "ABSTAIN"]
    spot_only: Literal["CE", "PE", "ABSTAIN"]
    fee_paise_per_side: int = FEE_PAISE
    stress_ticks_per_side: int = STRESS_TICKS


class Outcome(Record):
    side: Side
    status: Literal["blocked_at_issue", "no_entry", "unpriced_exit", "matured"]
    entry: Quote | None = None
    exit: Quote | None = None
    midpoint_pnl_inr: float | None = None
    net_inr: float | None = None
    stressed_inr: float | None = None
    conservative_floor_inr: float | None = None


class Review(Record):
    issue_id: Digest
    issue: Issue
    through: Instant
    # Explicitly retain only the entry/exit order windows, not the full simulated hour.
    receipts: tuple[tuple[Quote, ...], tuple[Quote, ...]]
    outcomes: tuple[Outcome, Outcome]
    selected_net_inr: float | None
    spot_only_net_inr: float | None
    no_trade_net_inr: Literal[0] = 0


class Package(Record):
    id: Digest
    issue: Issue
    review: Review | None = None


def key(kind, body):
    return digest(dict(kind=kind, body=body.model_dump(mode="json")))


def tick_of(leg):
    return Decimal(str(leg.instrument.tick))


def option_units(leg):
    # Displayed sizes are underlying units, not contract counts. Multiplier only affects cash.
    return leg.instrument.lot


def cash_quantity(leg):
    return option_units(leg) * leg.instrument.multiplier


def snap_tick(value, tick, rounding):
    return (Decimal(str(value)) / tick).to_integral_value(rounding=rounding)


def available(leg, quote, cut, *, at_issue=False):
    if quote is None:
        return ("missing_quote",)
    inst = leg.instrument
    failed = []
    if quote.symbol != inst.symbol or quote.instrument_version != inst.version():
        failed.append("instrument_mismatch")
    if not inst.valid_from <= quote.event <= quote.received <= cut or quote.received < inst.known_from:
        failed.append("unavailable_clock")
    if quote.received - quote.event > RECEIPT_AGE or at_issue and cut - quote.event > intraday.STEP:
        failed.append("stale_quote")
    if cut >= min(inst.expiry, inst.last_trade, inst.valid_until, inst.known_until or inst.valid_until):
        failed.append("expired_contract")
    # Reuse standard side/tick/liquidity checks, without inferring OI/volume for a simulated quote.
    book_checks = quality(inst, quote, 0)
    failed.extend(reason for reason in book_checks if reason != "missing_activity")
    if min(quote.ask_size or 0, quote.bid_size or 0) < option_units(leg):
        failed.append("insufficient_displayed_size")
    return tuple(dict.fromkeys(failed))


def parameters(evidence):
    chain = evidence.anchor.body.result
    model = evidence.model
    legs = []
    for contract in (model.call, model.put):
        line = next(item for item in chain.legs if item.instrument.contract == contract)
        q = line.quote
        if line.reasons or q is None or q.bid is None or q.ask is None or not line.mid_fit or not line.mid_fit.iv:
            raise ValueError("Paired chain is unavailable")
        half = (Decimal(str(q.ask)) - Decimal(str(q.bid))) / 2
        tick = Decimal(str(line.instrument.tick))
        legs.append(Leg(instrument=line.instrument, anchor_half_ticks=max(1, int(snap_tick(half,tick,ROUND_CEILING))),
                        bid_size=q.bid_size or 0, ask_size=q.ask_size or 0, iv=line.mid_fit.iv))
    return Terms(legs=tuple(legs), rate=model.rate, dividend=model.dividend)


def quote_for(terms, leg, sample, sequence):
    inst = leg.instrument
    t = (inst.expiry - sample.event).total_seconds() / intraday.YEAR
    fair = european(sample.spot.value, inst.strike, t, terms.rate, leg.iv, inst.side,
                    dividend=terms.dividend).price
    tick = tick_of(leg)
    bid = max(Decimal(1), snap_tick(fair, tick, ROUND_FLOOR) - leg.anchor_half_ticks)
    ask = max(bid + 1, snap_tick(fair, tick, ROUND_CEILING) + leg.anchor_half_ticks)
    # Book prices are synthesized from paired anchor IV, tick and spread, not tape mark prices.
    return Quote(event=sample.event, received=max(sample.spot.received, getattr(sample, inst.side).received),
                 sequence=sequence, symbol=inst.symbol, instrument_version=inst.version(),
                 bid=float(bid*tick), ask=float(ask*tick), bid_size=leg.bid_size, ask_size=leg.ask_size,
                 last=None, traded=None, volume=None, oi=None, prior_oi=None)


def rupees(value):
    return float(round(value, 2))


def stressed_charge(leg):
    return Decimal(FEE_PAISE * 2) / 100 + tick_of(leg) * STRESS_TICKS * 2 * cash_quantity(leg)


def scenario_rows(terms, leg, quote, prediction, spot, horizon):
    if prediction.reason or quote is None:
        return ()
    est = next(est for est in prediction.estimates if est.model == "ewma")
    i = leg.instrument
    tau = (i.expiry - horizon).total_seconds() / intraday.YEAR
    quant = cash_quantity(leg)
    rows = []
    for z, iv_move in SCENARIOS:
        future_spot = spot * exp(est.mean_log + z * sqrt(est.variance))
        fair = european(future_spot, i.strike, tau, terms.rate,
                        max(0.01, leg.iv + iv_move), i.side, dividend=terms.dividend).price
        tick = tick_of(leg)
        bid = max(Decimal(0), snap_tick(fair,tick,ROUND_FLOOR)-leg.anchor_half_ticks)*tick
        rows.append(rupees((bid-Decimal(str(quote.ask)))*quant-stressed_charge(leg)))
    return tuple(rows)


def freeze(minute, terms, closes, quotes):
    if (identity() != INSTALLED or not 1 <= minute <= 44 or len(closes) != minute or
            tuple(x.instrument.side for x in terms.legs) != ("CE", "PE")):
        raise ValueError("Invalid issue definition")
    a, b = (leg.instrument for leg in terms.legs)
    if (a.strike, a.expiry, a.lot, a.multiplier, a.tick) != (b.strike, b.expiry, b.lot, b.multiplier, b.tick):
        raise ValueError("Unmatched option pair")
    cutoff = closes[-1].end
    horizon = cutoff + HORIZON
    prediction = next(p for p in forecast.issue(closes, INSTALLED) if p.horizon == 15)
    candidates = []
    for leg, quote in zip(terms.legs, quotes, strict=True):
        # An after-cutoff receipt does not exist as far as this issue is concerned.
        if quote is not None and quote.received > cutoff:
            quote = None
        reasons = list(available(leg, quote, cutoff, at_issue=True))
        if prediction.reason:
            reasons.append(prediction.reason)
        if horizon + LATENCY + WINDOW >= min(leg.instrument.last_trade, leg.instrument.expiry,
                leg.instrument.valid_until, leg.instrument.known_until or leg.instrument.valid_until):
            reasons.append("expiry_boundary")
        pnl = () if reasons else scenario_rows(terms, leg, quote, prediction, closes[-1].spot, horizon)
        candidates.append(Candidate(side=leg.instrument.side, quote=quote, reasons=tuple(reasons),
                                    scenario_pnl_inr=pnl, mean_inr=rupees(fmean(pnl)) if pnl else None,
                                    worst_inr=min(pnl) if pnl else None))
    # A fixed illustrative gate, not a calibrated buy rule.
    passed = [c for c, leg in zip(candidates, terms.legs, strict=True) if c.mean_inr is not None
              and c.mean_inr > 0 and c.worst_inr >= -.25 * c.quote.ask * cash_quantity(leg)]
    chosen = max(passed, key=lambda c: (c.mean_inr, c.worst_inr, c.side)).side if passed else "ABSTAIN"
    basic = "ABSTAIN"
    if not prediction.reason:
        mean = next(e.mean_log for e in prediction.estimates if e.model == "drift")
        side = "CE" if mean > 0 else "PE"
        if mean and not next(c.reasons for c in candidates if c.side == side):
            basic = side
    return Issue(source=INSTALLED, minute=minute, cutoff=cutoff, horizon=horizon, terms=terms, closes=closes,
                 prediction=prediction, legs=tuple(candidates), illustrative_choice=chosen, spot_only=basic)


def observed_issue(evidence, minute):
    terms = parameters(evidence)
    closes = forecasts.observe(evidence.series.minutes[:minute], False)
    sample = evidence.samples[minute*4-1]
    quotes = tuple(quote_for(terms, leg, sample, (minute*4-1)*2+i)
                   for i, leg in enumerate(terms.legs))
    return freeze(minute, terms, closes, quotes)


def first_quote(leg, receipts, opens):
    for q in sorted(receipts, key=lambda x: (x.received, x.sequence)):
        if opens <= q.event <= q.received <= opens + WINDOW and not available(leg, q, q.received):
            return q
    return None


def score(issue, receipts):
    through = issue.horizon + LATENCY + WINDOW
    outcomes = []
    for leg, candidate, rows in zip(issue.terms.legs, issue.legs, receipts, strict=True):
        side = candidate.side
        if len({q.sequence for q in rows}) != len(rows):
            raise ValueError("Duplicate book sequence")
        if any(not any(start <= q.event <= q.received <= start + WINDOW for start in
                       (issue.cutoff+LATENCY, issue.horizon+LATENCY)) for q in rows):
            raise ValueError("Outcome receipt outside scoring window")
        entry = None if candidate.reasons else first_quote(leg, rows, issue.cutoff+LATENCY)
        if not entry:
            outcomes.append(Outcome(side=side, status="blocked_at_issue" if candidate.reasons else "no_entry"))
            continue
        end = first_quote(leg, rows, issue.horizon+LATENCY)
        quantity = cash_quantity(leg)
        floor = -Decimal(str(entry.ask)) * quantity - stressed_charge(leg)
        if not end:
            outcomes.append(Outcome(side=side,status="unpriced_exit",entry=entry,conservative_floor_inr=rupees(floor)))
            continue
        e, x = Decimal(str(entry.ask)), Decimal(str(end.bid))
        mid = ((x+Decimal(str(end.ask)))-(e+Decimal(str(entry.bid))))*quantity/2
        gross = (x-e)*quantity
        outcomes.append(Outcome(side=side,status="matured",entry=entry,exit=end,midpoint_pnl_inr=rupees(mid),
                                net_inr=rupees(gross-Decimal(FEE_PAISE*2)/100),
                                stressed_inr=rupees(gross-stressed_charge(leg))))
    def net(side):
        if side == "ABSTAIN":
            return 0.
        row = next(o for o in outcomes if o.side == side)
        return 0. if row.status == "no_entry" else row.net_inr
    return Review(issue_id=key(ISSUE,issue), issue=issue, through=through, receipts=receipts,
                  outcomes=tuple(outcomes), selected_net_inr=net(issue.illustrative_choice),
                  spot_only_net_inr=net(issue.spot_only))


def observed_review(issue, evidence):
    opens = (issue.cutoff + LATENCY, issue.horizon + LATENCY)
    windows = tuple((idx, sample) for idx, sample in enumerate(evidence.samples)
                    if any(start <= sample.event <= start + WINDOW for start in opens))
    receipt_sets = []
    for leg_idx, leg in enumerate(issue.terms.legs):
        quotes = (quote_for(issue.terms, leg, sample, idx*2+leg_idx) for idx, sample in windows)
        receipt_sets.append(tuple(q for q in quotes
                            if any(s <= q.event <= q.received <= s+WINDOW for s in opens)))
    return score(issue, tuple(receipt_sets))


def path(store, key):
    saved = store.get(key, tape.KIND)
    if saved.get("source") != tape.INSTALLED or tape.sources() != tape.INSTALLED:
        raise ValueError("Tape version differs")
    return tape.verified(canonical(dict(id=key,body=saved)).encode()).body


def create(store: Store, req: Request):
    issue = observed_issue(path(store,req.tape),req.minute)
    return Package(id=store.put(ISSUE, issue.model_dump(mode="json")),issue=issue)


def checked_issue(value):
    issue = value if isinstance(value, Issue) else Issue.model_validate_json(canonical(value))
    if freeze(issue.minute,issue.terms,issue.closes,tuple(c.quote for c in issue.legs)) != issue:
        raise ValueError("Issue replay differs")
    return issue


def review(store: Store, issue_id: str, req: Reveal):
    issue = checked_issue(store.get(issue_id,ISSUE))
    evidence = path(store,req.tape)
    if key(ISSUE, issue) != issue_id or observed_issue(evidence,issue.minute) != issue:
        raise ValueError("Replay cutoff or prefix differs")
    result = observed_review(issue,evidence)
    return Package(id=store.put(REVIEW,result.model_dump(mode="json")),issue=issue,review=result)


def read(store: Store, id: str):
    # The registry has separate kinds and enforces canonical content identity on each get.
    try:
        raw = store.get(id,ISSUE)
    except ValueError as exc:
        if str(exc) != "Artifact unavailable or wrong type":
            raise
        result = Review.model_validate_json(canonical(store.get(id,REVIEW)))
        issue = checked_issue(result.issue)
        if result != score(issue,result.receipts) or result.issue != checked_issue(store.get(result.issue_id,ISSUE)):
            raise ValueError("Outcome replay differs")
        return Package(id=id,issue=issue,review=result)
    return Package(id=id,issue=checked_issue(raw))


def export(store: Store, id: str):
    return canonical(read(store,id).model_dump(mode="json")).encode()


def verify(raw: bytes):
    package = Package.model_validate_json(raw)
    if canonical(package.model_dump(mode="json")).encode() != raw:
        raise ValueError("Noncanonical package")
    issue = checked_issue(package.issue)
    result = package.review
    if result is None:
        if key(ISSUE,issue) != package.id:
            raise ValueError("Issue identity differs")
    elif score(issue,result.receipts) != result or key(REVIEW,result) != package.id:
        raise ValueError("Review identity differs")
    return package


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        with args.file.open("rb") as stream:
            raw = stream.read(128_001)
        if len(raw) > 128_000:
            raise ValueError("Oversized decision export")
        evidence = verify(raw)
    except (OSError, ValueError):
        parser.error("Invalid decision export or different calculation version")
    print(json.dumps(dict(id=evidence.id, verified=True, signal=evidence.issue.signal, execution=evidence.issue.execution)))
