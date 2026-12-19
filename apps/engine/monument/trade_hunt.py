"""Synthetic-only causal 10-second activity scan bound to a frozen Monument rank."""
from datetime import timedelta
from decimal import Decimal
from math import fsum
from pathlib import Path
from typing import Literal

from pydantic import Field

from data.index_chain import Digest, Identifier, Instant, Quote, Record
from evidence.storage import canonical, digest
from monument import candidate_rank as rank, decisions, intraday
from qresearch.index_options import european

KIND = "monument_trade_hunt_research_v1"
STEP = timedelta(seconds=10)
PULSE = 179  # Fixed source event, not relative to whichever cutoff is requested.
UNITS = "fictional_option_trade_units"
Pattern = Literal["burst", "missing", "late", "reset", "zero_history"]


def identity():
    return digest(dict(scanner=digest(Path(__file__).read_bytes()), ranking=rank.identity()))


INSTALLED = identity()


class SideRule(Record):
    min_rvol: float = Field(default=3., ge=1., le=100.)
    min_increment: int = Field(default=500, ge=0, le=1_000_000)
    max_spread_ticks: int = Field(default=24, ge=1, le=1000)
    min_premium_move: float | None = Field(default=None, ge=0., le=10_000.)


class Settings(Record):
    history_windows: int = Field(default=8, ge=2, le=12)
    pattern: Pattern = "burst"
    ce: SideRule = Field(default_factory=SideRule)
    pe: SideRule = Field(default_factory=SideRule)


class Counter(Record):
    contract: Identifier
    version: Digest
    session: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    sequence: int = Field(ge=0, le=360)
    event: Instant
    received: Instant
    cumulative: int = Field(ge=0, le=10**9)


class Window(Record):
    start: Instant
    end: Instant
    deadline: Instant
    opening: Counter | None
    closing: Counter | None
    increment: int | None
    reason: str | None


class Activity(Record):
    current: Window | None
    prior: tuple[Window, ...]
    expected_units: float | None
    rvol: float | None
    reasons: tuple[str, ...]


class Premium(Record):
    prior_quote: Quote | None
    current_quote: Quote | None
    interval_seconds: Literal[15] = 15
    movement_points: float | None
    movement_percent: float | None
    prior_model_delta: float | None
    delta_adjusted_movement_points: float | None
    reasons: tuple[str, ...]


class Check(Record):
    name: str
    state: Literal["PASS","FAIL","UNKNOWN","NOT_REQUIRED"]
    value: float | None
    threshold: float | None
    unit: str


class Candidate(Record):
    contract: Identifier
    side: decisions.Side
    cycle: Literal["weekly","monthly"]
    strike: float
    expiry: Instant
    activity: Activity | None
    premium: Premium | None
    spread_ticks: float | None
    checks: tuple[Check,...]
    economic_rank: int | None
    economic_reasons: tuple[str,...]
    state: Literal["ACTIVITY_ONLY","RESEARCH_CANDIDATE","BELOW_THRESHOLDS","INSUFFICIENT_EVIDENCE"]


class Report(Record):
    classification: Literal["synthetic-trade-hunt-research"] = "synthetic-trade-hunt-research"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"
    execution: Literal["disabled"] = "disabled"
    source: Digest
    rank_issue: Digest
    cutoff: Instant
    settings: Settings
    candidates: tuple[Candidate,...] = Field(min_length=2,max_length=2*rank.MAX_GROUPS)
    no_trade: Literal[True] = True
    source_notes: tuple[str,...] = (
        "Cumulative volume comes from a separate, deterministic 10-second fictional event feed.",
        "A window freezes at its own end plus ten seconds; its late receipt never repairs that window.",
        "Premium comparisons use the same contract on the chart's actual 15-second modeled quote clock.",
        "Activity, option-model delta, and signed trade flow are distinct; signed flow is unavailable.",
        "Activity gates and original illustrative rank are separate. No candidate authorizes risk or orders.",
        "The 7x/35000 operating example remains unvalidated and inactive; these are synthetic test thresholds.",
    )


class Export(Record):
    id: Digest
    body: Report


def counter_feed(contract, version, session, start, last, pattern):
    if not 0 <= last <= 359:
        raise ValueError("Bounded one-hour synthetic activity feed")
    total = 0
    rows = []
    for i in range(last+1):
        t = start + i*STEP
        if i == PULSE and pattern=="reset":
            total = 5
        elif i == PULSE:
            total += 700
        elif i and not (pattern=="zero_history" and PULSE-13 <= i < PULSE):
            total += 35 + int(digest([contract,i])[:4],16)%21
        if i == PULSE and pattern=="missing":
            continue
        age = timedelta(seconds=11) if i == PULSE and pattern=="late" else timedelta(milliseconds=120)
        rows.append(Counter(contract=contract,version=version,session=session,sequence=i,
                            event=t,received=t+age,cumulative=total))
    return tuple(rows)


def activity_for(rows, contract, version, session, start, cutoff, count):
    elapsed = (cutoff-start)//STEP
    last = elapsed-1
    if cutoff != start + elapsed*STEP or not 0 <= last <= 359 or not 2 <= count <= 12:
        raise ValueError("Invalid synthetic activity clock")
    # Future receipts are unobserved, including their counter values. Events outside
    # this cycle cannot enter the matching universe or trigger a duplicate.
    received = {}
    for item in rows:
        if item.received > cutoff:
            continue
        if ((item.contract,item.version,item.session)!=(contract,version,session)
                or item.event != start + item.sequence*STEP
                or item.sequence > last or item.received < item.event or item.sequence in received):
            raise ValueError("Duplicate, reversed or mismatched counter observation")
        received[item.sequence] = item

    def window(i):
        if i < 1:
            return None
        t = start+i*STEP
        deadline = t+STEP
        a,b = received.get(i-1),received.get(i)
        # Each endpoint becomes eligible at its own deadline and remains
        # ineligible as a reference if it missed that deadline.
        left = a if a is not None and a.received <= t else None
        right = b if b is not None and b.received <= deadline else None
        if left is None or right is None:
            inc,why = None,"missing_or_late_endpoint"
        elif right.cumulative < left.cumulative:
            inc,why = None,"counter_reset"
        else:
            inc,why = right.cumulative-left.cumulative,None
        return Window(start=t-STEP,end=t,deadline=deadline,opening=left,closing=right,increment=inc,reason=why)

    current = window(last)
    prior = tuple(w for i in range(last-count,last) if (w:=window(i)) is not None)
    notes = []
    if current is None:
        notes.append("current_warmup")
    elif current.reason:
        notes.append(current.reason)
    expect, rvol = None,None
    if len(prior)!=count:
        notes.append("baseline_warmup")
    elif any(row.increment is None for row in prior):
        notes.append("baseline_gap_or_reset")
    else:
        expect = fsum(row.increment for row in prior)/count
        if expect==0:
            notes.append("zero_expected_volume")
        elif current is not None and current.increment is not None:
            rvol = current.increment/expect
    return Activity(current=current,prior=prior,expected_units=expect,rvol=rvol,reasons=tuple(notes))


def premium_for(terms, leg, q_now, prior, cutoff, prior_index):
    now_rejects = decisions.available(leg,q_now,cutoff,at_issue=True)
    q_prev = decisions.quote_for(terms,leg,prior,prior_index)
    past_rejects = decisions.available(leg,q_prev,prior.event+intraday.STEP,at_issue=True)
    if q_prev.received > min(cutoff,prior.event+intraday.STEP):
        q_prev = None
        past_rejects = ("missing_prior_quote",)
    if q_now is not None and q_now.received > cutoff:
        q_now = None
    reasons = tuple(f"current:{reason}" for reason in now_rejects) + tuple(
        f"prior:{reason}" for reason in past_rejects)
    move,pct,delta,resid = None,None,None,None
    if not reasons:
        if q_now.event-q_prev.event != intraday.STEP:
            reasons = ("nonconsecutive_premium_observations",)
        else:
            a,b = (sum(Decimal(str(x)) for x in (q.bid,q.ask))/2 for q in (q_prev,q_now))
            move,pct = float(b-a),float(100*(b-a)/a)
            years = (leg.instrument.expiry-prior.event).total_seconds()/intraday.YEAR
            delta = european(prior.spot.value,leg.instrument.strike,years,terms.rate,leg.iv,
                             leg.instrument.side,dividend=terms.dividend).delta
    return Premium(prior_quote=q_prev,current_quote=q_now,movement_points=move,movement_percent=pct,
                   prior_model_delta=delta,delta_adjusted_movement_points=resid,reasons=reasons)


def threshold(name,value,bound,unit,*,ceiling=False):
    status = "NOT_REQUIRED" if bound is None else (
        "UNKNOWN" if value is None else (
            "PASS" if (value <= bound if ceiling else value >= bound) else "FAIL"))
    return Check(name=name,state=status,value=value,threshold=bound,unit=unit)


def evaluate(evidence, companion, frozen, config):
    if (frozen.review is not None or identity()!=INSTALLED
            or rank.freeze(evidence,companion,frozen.book.minute)!=frozen):
        raise ValueError("Need the matching frozen rank issue and synthetic inputs")
    minute,cutoff = frozen.book.minute,frozen.book.cutoff
    start = evidence.model.start
    current_idx = minute*4-1
    slot = (cutoff-start)//STEP - 1
    rows = []
    for i,pair in enumerate(frozen.book.pairs):
        issue = pair.issue
        for j in (0,1):
            candidate = frozen.book.candidates[2*i+j]
            activity,premium,spread = None,None,None
            parameters = config.ce if candidate.side=="CE" else config.pe
            if issue is not None:
                leg=issue.terms.legs[j]
                session = evidence.anchor.body.inputs.session
                version = leg.instrument.version()
                source = counter_feed(candidate.contract,version,session,start,slot,config.pattern)
                activity = activity_for(source,candidate.contract,version,session,start,cutoff,config.history_windows)
                current = issue.legs[j].quote
                prior = evidence.samples[current_idx-1]
                premium = premium_for(issue.terms,leg,current,prior,cutoff,current_idx-1)
                if premium.prior_model_delta is not None:
                    dx = evidence.samples[current_idx].spot.value-prior.spot.value
                    premium = premium.model_copy(update={
                        "delta_adjusted_movement_points":premium.movement_points-premium.prior_model_delta*dx})
                if not decisions.available(leg,current,cutoff,at_issue=True):
                    spread = float((Decimal(str(current.ask))-Decimal(str(current.bid)))/
                                   Decimal(str(leg.instrument.tick)))
            checks = (
                threshold("incremental_volume",activity.current.increment if activity and activity.current else None,
                          parameters.min_increment,UNITS),
                threshold("relative_volume",activity.rvol if activity else None,parameters.min_rvol,"ratio"),
                threshold("spread",spread,parameters.max_spread_ticks,"ticks",ceiling=True),
                threshold("premium_movement",premium.movement_points if premium else None,
                          parameters.min_premium_move,"points_on_15_second_quote_clock"),
            )
            if any(x.state=="UNKNOWN" for x in checks):
                state="INSUFFICIENT_EVIDENCE"
            elif any(x.state=="FAIL" for x in checks):
                state="BELOW_THRESHOLDS"
            else:
                state="RESEARCH_CANDIDATE" if candidate.illustrative_rank is not None else "ACTIVITY_ONLY"
            rows.append(Candidate(
                contract=candidate.contract,side=candidate.side,cycle=candidate.cycle,strike=candidate.strike,
                expiry=candidate.expiry,activity=activity,premium=premium,spread_ticks=spread,checks=checks,
                economic_rank=candidate.illustrative_rank,economic_reasons=candidate.reasons,state=state,
            ))
    body = Report(source=INSTALLED,rank_issue=frozen.id,cutoff=cutoff,settings=config,candidates=tuple(rows))
    return Export(id=decisions.key(KIND,body),body=body)


def main():
    import argparse
    import json

    from monument import snapshots, tape

    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest="command",required=True)
    for command in ("scan","verify"):
        p=commands.add_parser(command)
        p.add_argument("--rank",type=Path,required=True)
        p.add_argument("--tape",type=Path,required=True)
        p.add_argument("--companion",type=Path,required=True)
        if command=="scan":
            p.add_argument("--settings",type=Path)
            p.add_argument("--output",type=Path,required=True)
        else:
            p.add_argument("--report",type=Path,required=True)
    args=parser.parse_args()
    try:
        frozen=rank.load_package(args.rank)
        if frozen.review is not None:
            raise ValueError("Use a frozen rank issue, not an outcome review")
        ev=tape.replay(rank.bounded_read(args.tape,2_000_000)).body
        companion=snapshots.replay(rank.bounded_read(args.companion,8_000_000))
        if args.command=="scan":
            config=Settings.model_validate_json(rank.bounded_read(args.settings,4096)) if args.settings else Settings()
        else:
            raw=rank.bounded_read(args.report,2_000_000)
            config=Export.model_validate_json(raw).body.settings
        result=evaluate(ev,companion,frozen,config)
        computed=canonical(result.model_dump(mode="json")).encode()
        if args.command=="scan":
            with args.output.open("xb") as f:
                f.write(computed)
        elif raw!=computed:
            raise ValueError("Trade Hunt artifact does not replay")
    except (OSError,ValueError) as exc:
        parser.error(f"Trade Hunt refused: {exc}")
    print(json.dumps(dict(id=result.id,classification=result.body.classification,signal=result.body.signal,
                          execution=result.body.execution,candidates=len(result.body.candidates))))


if __name__=="__main__":
    main()
