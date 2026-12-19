"""Bounded synthetic strike/expiry decision replay, never an executable scan."""
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from typing import Literal

from pydantic import Field

from data.index_chain import Cycle, Digest, Identifier, Instant, Record
from data.synthetic_chain import SyntheticChain
from evidence.storage import canonical, digest
from monument import decisions, forecasts, snapshots, tape

MAX_STRIKES_PER_EXPIRY = 3
MAX_GROUPS = 2 * MAX_STRIKES_PER_EXPIRY
ISSUE_KIND = "monument_candidate_rank_v1"
REVIEW_KIND = "monument_candidate_rank_review_v1"


def identity():
    return digest(dict(source=digest(Path(__file__).read_bytes()), decision=decisions.identity()))


INSTALLED = identity()


class Pair(Record):
    cycle: Cycle
    strike: float
    expiry: Instant
    contracts: tuple[Identifier, Identifier]
    issue: decisions.Issue | None
    reasons: tuple[str, ...] = ()


class Candidate(Record):
    cycle: Cycle
    contract: Identifier
    side: decisions.Side
    strike: float
    expiry: Instant
    reasons: tuple[str, ...]
    entry_proxy_inr: float | None = None
    mean_stressed_inr: float | None = None
    worst_stressed_inr: float | None = None
    mean_fraction_of_cost: float | None = None
    worst_fraction_of_cost: float | None = None
    illustrative_rank: int | None = Field(default=None, ge=1, le=2*MAX_GROUPS)


class Book(Record):
    classification: Literal["synthetic-quote-replay"] = "synthetic-quote-replay"
    execution: Literal["disabled"] = "disabled"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"
    source: Digest
    minute: int = Field(ge=1, le=44)
    cutoff: Instant
    horizon: Instant
    anchors: tuple[Digest, Digest]
    strike_reference_spot: float
    strike_reference: Literal["last_closed_spot", "initial_spot_grid_only"]
    pairs: tuple[Pair, ...] = Field(min_length=1, max_length=MAX_GROUPS)
    candidates: tuple[Candidate, ...] = Field(min_length=2, max_length=2*MAX_GROUPS)
    selected_contract: Identifier | None


class Review(Record):
    issue_id: Digest
    book: Book
    pairs: tuple[decisions.Review | None, ...] = Field(min_length=1, max_length=MAX_GROUPS)
    selected_net_inr: float | None
    no_trade_net_inr: Literal[0] = 0


class Package(Record):
    id: Digest
    book: Book
    review: Review | None = None


def context(p):
    c = p.body.inputs
    return (c.provider,c.rights,c.underlying,c.session,c.scenario,c.cutoff,c.spot,
            c.future,c.future_expiry,c.vix,c.rate,c.dividend)


def matched_anchors(primary, companion):
    pair = (primary, companion)
    for p in pair:
        snapshots.replay(canonical(p.model_dump(mode="json")).encode())
        c = p.body.inputs
        if c != SyntheticChain().snapshot(c.cycle,c.scenario):
            raise ValueError("Ranking requires original synthetic chain fixtures")
    cycles = {p.body.inputs.cycle for p in pair}
    if cycles != {"weekly","monthly"} or context(primary) != context(companion):
        raise ValueError("Rank only synchronized weekly and monthly snapshots")
    return tuple(sorted(pair,key=lambda p:p.body.inputs.expiry))


def terms(lines, chain):
    entries, failed = [], []
    for line in lines:
        q, inst = line.quote,line.instrument
        if line.reasons or q is None or q.bid is None or q.ask is None or not line.mid_fit or not line.mid_fit.iv:
            failed.extend(f"{inst.side}:{r}" for r in (line.reasons or ("missing_anchor_bid_ask_or_iv",)))
            continue
        tick = Decimal(str(inst.tick))
        half = (Decimal(str(q.ask))-Decimal(str(q.bid)))/2
        entries.append(decisions.Leg(
            instrument=inst,anchor_half_ticks=max(1,int(decisions.snap_tick(half,tick,ROUND_CEILING))),
            bid_size=q.bid_size or 0,ask_size=q.ask_size or 0,iv=line.mid_fit.iv,
        ))
    if failed:
        return None,tuple(failed)
    return decisions.Terms(legs=tuple(entries),rate=chain.rate,dividend=chain.dividend),()


def ranking_row(pair, i):
    base = dict(cycle=pair.cycle,contract=pair.contracts[i],side=("CE","PE")[i],
                strike=pair.strike,expiry=pair.expiry)
    if pair.issue is None:
        return Candidate(**base,reasons=pair.reasons)
    c = pair.issue.legs[i]
    if c.reasons:
        return Candidate(**base,reasons=c.reasons)
    q, leg = c.quote,pair.issue.terms.legs[i]
    premium = Decimal(str(q.ask))*decisions.cash_quantity(leg)
    stressed_cost = premium+decisions.stressed_charge(leg)
    mean, worst = Decimal(str(c.mean_inr)), Decimal(str(c.worst_inr))
    reasons = []
    if mean <= 0:
        reasons.append("nonpositive_stressed_scenario_mean")
    if worst < -premium/4:
        reasons.append("worst_scenario_below_quarter_premium")
    return Candidate(
        **base,reasons=tuple(reasons),entry_proxy_inr=decisions.rupees(stressed_cost),
        mean_stressed_inr=c.mean_inr,worst_stressed_inr=c.worst_inr,
        mean_fraction_of_cost=float(round(mean/stressed_cost,8)),
        worst_fraction_of_cost=float(round(worst/stressed_cost,8)),
    )


def ranks(candidates):
    ordered = sorted([c for c in candidates if not c.reasons],key=lambda c:(
        -c.mean_fraction_of_cost,-c.worst_fraction_of_cost,c.expiry,c.strike,c.contract,
    ))
    numbers = {c.contract:i for i,c in enumerate(ordered,1)}
    return (tuple(c.model_copy(update={"illustrative_rank":numbers.get(c.contract)}) for c in candidates),
            ordered[0].contract if ordered else None)


def observed_book(evidence, companion, minute):
    if type(minute) is not int or not 1 <= minute <= 44 or INSTALLED != identity():
        raise ValueError("Invalid ranking clock or source")
    anchors = matched_anchors(evidence.anchor,companion)
    closes = forecasts.observe(evidence.series.minutes[:minute],False)
    cut = closes[-1].end
    last = evidence.samples[minute*4-1]
    seen_spot = closes[-1].spot
    ref = seen_spot if seen_spot is not None else evidence.anchor.body.result.spot.value
    groups = []
    for slot, anchor in enumerate(anchors):
        chain = anchor.body.result
        by_strike = {}
        for line in chain.legs:
            by_strike.setdefault(line.instrument.strike, {})[line.instrument.side] = line
        nearest = sorted(by_strike,key=lambda k:(abs(k-ref),k))[:MAX_STRIKES_PER_EXPIRY]
        for j, strike in enumerate(nearest):
            lines = tuple(by_strike[strike][side] for side in ("CE","PE"))
            input_terms, reasons = terms(lines,chain)
            issue = None
            if input_terms is not None:
                seq = (minute*4-1)*(2*MAX_GROUPS) + (slot*MAX_STRIKES_PER_EXPIRY+j)*2
                # The deterministic synthetic scenario delays a side lane (not a measured venue).
                quotes = tuple(decisions.quote_for(input_terms,leg,last,seq+i)
                               for i,leg in enumerate(input_terms.legs))
                issue = decisions.freeze(minute,input_terms,closes,quotes)
            groups.append(Pair(
                cycle=chain.cycle,strike=strike,expiry=chain.expiry,
                contracts=tuple(line.instrument.contract for line in lines),issue=issue,reasons=reasons,
            ))
    rows, selected = ranks(tuple(ranking_row(pair,i) for pair in groups for i in (0,1)))
    return Book(
        source=INSTALLED,minute=minute,cutoff=cut,horizon=cut+decisions.HORIZON,
        anchors=tuple(p.id for p in anchors),strike_reference_spot=ref,
        strike_reference="last_closed_spot" if seen_spot is not None else "initial_spot_grid_only",
        pairs=tuple(groups),candidates=rows,selected_contract=selected,
    )


def freeze(evidence, companion, minute):
    book = observed_book(evidence,companion,minute)
    return Package(id=decisions.key(ISSUE_KIND,book),book=book)


def reveal(frozen, evidence, companion):
    original = freeze(evidence,companion,frozen.book.minute)
    if frozen != original:
        raise ValueError("Frozen ranking or issue prefix differs")
    runs, selected_net = [], 0.0 if frozen.book.selected_contract is None else None
    for pair in frozen.book.pairs:
        result = decisions.observed_review(pair.issue,evidence) if pair.issue is not None else None
        runs.append(result)
        if result and frozen.book.selected_contract in pair.contracts:
            outcome = result.outcomes[pair.contracts.index(frozen.book.selected_contract)]
            selected_net = 0.0 if outcome.status == "no_entry" else outcome.net_inr
    review = Review(issue_id=frozen.id,book=frozen.book,pairs=tuple(runs),selected_net_inr=selected_net)
    return Package(id=decisions.key(REVIEW_KIND,review),book=frozen.book,review=review)


def bounded_read(path, ceiling):
    with path.open("rb") as f:
        raw = f.read(ceiling+1)
    if len(raw) > ceiling:
        raise ValueError("Oversize exported evidence")
    return raw


def load_package(path):
    raw = bounded_read(path,2_000_000)
    package = Package.model_validate_json(raw)
    value = package.review if package.review is not None else package.book
    kind = REVIEW_KIND if package.review is not None else ISSUE_KIND
    if (raw != canonical(package.model_dump(mode="json")).encode() or value is None or
            decisions.key(kind,value) != package.id):
        raise ValueError("Invalid rank package encoding or identity")
    return package


def replay(path, evidence, companion):
    observed = load_package(path)
    fresh = freeze(evidence,companion,observed.book.minute)
    expected = fresh if observed.review is None else reveal(fresh,evidence,companion)
    if expected != observed:
        raise ValueError("Rank artifact does not replay")
    return expected


def main():
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    sp = parser.add_subparsers(dest="command",required=True)
    for mode in ("freeze","reveal","verify"):
        p = sp.add_parser(mode)
        p.add_argument("--tape",required=True,type=Path,help="Verified linked-chart simulation export")
        p.add_argument("--companion",required=True,type=Path,help="Same scenario and cutoff, opposite-expiry chain export")
        if mode == "freeze":
            p.add_argument("--minute",required=True,type=int,choices=range(1,45))
        else:
            p.add_argument("--package",required=True,type=Path)
        if mode != "verify":
            p.add_argument("--output",required=True,type=Path)
    args = parser.parse_args()
    try:
        ev = tape.replay(bounded_read(args.tape,2_000_000)).body
        companion = snapshots.replay(bounded_read(args.companion,8_000_000))
        if args.command == "freeze":
            result = freeze(ev,companion,args.minute)
        elif args.command == "reveal":
            result = reveal(load_package(args.package),ev,companion)
        else:
            result = replay(args.package,ev,companion)
        if args.command != "verify":
            with args.output.open("xb") as f:
                f.write(canonical(result.model_dump(mode="json")).encode())
    except (ValueError,OSError) as exc:
        parser.error(f"Rank replay refused: {exc}")
    print(json.dumps(dict(
        id=result.id,classification=result.book.classification,execution=result.book.execution,
        signal=result.book.signal,candidates=len(result.book.candidates),
        ranked=sum(c.illustrative_rank is not None for c in result.book.candidates),
        review=result.review is not None,
    )))


if __name__ == "__main__":
    main()
