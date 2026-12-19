"""Isolated, one-lot synthetic paper rehearsal of an already frozen decision."""
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
import json
from pathlib import Path
from typing import Literal

from pydantic import Field

from data.index_chain import Digest, Instant, Record
from evidence.json_cli import remove_record_terminator
from evidence.storage import canonical, digest
from monument import decisions as d

PROTOCOL = "monument_offline_paper_rehearsal_v1"
DRILL_PROTOCOL = "monument_offline_paper_failure_drill_v1"
DRILL_SOURCE = digest([d.INSTALLED, digest(Path(__file__).read_bytes())])
STAGES = ("issue", "entry", "exit")
FAULT_DELAY = timedelta(seconds=4)
RECOVERY_AFTER = timedelta(seconds=20)
DrillScenario = Literal["baseline", "entry_quote_lost", "exit_bid_lost", "exit_quote_stale", "exit_bid_recovers"]

MAX_ENTRY_DRIFT_TICKS = 400  # Absolute bound on a user-supplied synthetic limit, not an execution default.


def paise(price, quantity):
    return int((Decimal(str(price)) * quantity * 100).to_integral_value(rounding=ROUND_HALF_UP))


class Plan(Record):
    issue_id: Digest
    cutoff: Instant
    side: Literal["CE","PE"]
    contract_version: Digest
    lot: int = Field(gt=0)
    multiplier: int = Field(gt=0)
    starting_cash_paise: int = Field(gt=0,le=10**10)
    max_loss_paise: int = Field(gt=0,le=10**10)
    entry_limit: float = Field(gt=0)
    cost_reservation_paise: int = Field(gt=0)
    fee_paise_per_side: int = Field(ge=0)
    classification: Literal["synthetic-offline-paper"] = "synthetic-offline-paper"
    execution: Literal["disabled"] = "disabled"
    signal: Literal["NO SIGNAL"] = "NO SIGNAL"


class Registration(Record):
    id: Digest
    body: Plan


class Event(Record):
    previous: Digest
    sequence: int = Field(ge=1,le=3)
    clock: Instant
    type: Literal["paper-entry","paper-exit"]
    event_id: Digest
    signed_lots: Literal[-1,1]
    premium: float
    fee_paise: int
    cash_after_paise: int
    quote_sequence: int


def register(issue_package, side, cash, max_loss, limit):
    if issue_package.review is not None:
        raise ValueError("Register from an issue-only export, not a review")
    issue=issue_package.issue
    selected=next((c for c in issue.legs if c.side==side),None)
    leg=next((l for l in issue.terms.legs if l.instrument.side==side),None)
    if selected is None or leg is None or selected.reasons or selected.quote is None or selected.quote.ask is None:
        raise ValueError("This leg was unavailable at issue")
    tick=Decimal(str(leg.instrument.tick))
    ask=Decimal(str(selected.quote.ask))
    limit=Decimal(str(limit))
    if not limit.is_finite() or limit < ask or limit % tick or limit > ask+MAX_ENTRY_DRIFT_TICKS*tick:
        raise ValueError("Use an on-tick entry limit between the visible ask and the configured drift bound")
    bound=int((limit*d.cash_quantity(leg)*100).to_integral_value(rounding=ROUND_CEILING))
    reserve=bound+2*issue.fee_paise_per_side
    if reserve > cash or reserve > max_loss:
        raise ValueError("Full premium and both fees exceed the simulated cash or risk cap")
    p=Plan(issue_id=issue_package.id,cutoff=issue.cutoff,side=side,contract_version=leg.instrument.version(),
           lot=leg.instrument.lot,multiplier=leg.instrument.multiplier,starting_cash_paise=cash,
           max_loss_paise=max_loss,entry_limit=float(limit),cost_reservation_paise=reserve,
           fee_paise_per_side=issue.fee_paise_per_side)
    return Registration(id=digest([PROTOCOL,p.model_dump(mode="json")]),body=p)


def rehearse(registration, review_package):
    r=review_package.review
    p=registration.body
    if r is None or r.issue_id!=p.issue_id:
        raise ValueError("Mismatched immutable decision and review")
    frozen=d.Package(id=r.issue_id,issue=r.issue)
    if register(frozen,p.side,p.starting_cash_paise,p.max_loss_paise,p.entry_limit)!=registration:
        raise ValueError("Simulated intent or risk cap differs from registration")
    quote=next(o for o in r.outcomes if o.side==p.side)
    cash=p.starting_cash_paise
    events=[]
    previous=registration.id
    units=p.lot*p.multiplier

    def append(kind, book, change, premium):
        nonlocal cash, previous
        if events and book.received<=events[-1].clock:
            raise ValueError("Reversed or duplicated simulation event")
        cash += change*paise(premium,units)-p.fee_paise_per_side
        if cash<0:
            raise ValueError("Paper cash invariant failed")
        values=dict(previous=previous,sequence=len(events)+1,clock=book.received,
                    type=kind,signed_lots=-change,premium=premium,fee_paise=p.fee_paise_per_side,
                    cash_after_paise=cash,quote_sequence=book.sequence)
        stable={**values,"clock":book.received.isoformat()}
        previous=digest(stable)
        events.append(Event(**values,event_id=previous))

    status="no_entry"
    lots=0
    if quote.entry is not None:
        if quote.entry.ask>p.entry_limit:
            status="entry_limit_exceeded"
        else:
            append("paper-entry",quote.entry,-1,quote.entry.ask)
            lots=1
            status="open_unpriced"
            if quote.exit is not None:
                append("paper-exit",quote.exit,1,quote.exit.bid)
                lots=0
                status="closed"
    pnl=cash-p.starting_cash_paise if status!="open_unpriced" else None
    if status=="closed" and pnl!=paise(quote.net_inr,1):
        raise ValueError("Paper cash does not reconcile to quote-side review")
    body=dict(protocol=PROTOCOL,registration=registration.model_dump(mode="json"),
              review_id=review_package.id,status=status,execution="disabled",signal="NO SIGNAL",
              paper_only=True,events=[e.model_dump(mode="json") for e in events],open_lots=lots,
              ending_cash_paise=cash,realized_pnl_paise=pnl,
              limitations=["Synthetic quote-side proxies, no broker orders or fills.",
                           "Registration establishes reproducible identity, not evidence of external timing.",
                           "An unpriced open position is not a realized loss or a realized gain."])
    return dict(id=digest(body),body=body)


class DrillPlan(Record):
    registration: Registration
    issue: d.Package
    scenario: DrillScenario
    source: Digest


class DrillPacket(Record):
    id: Digest
    body: DrillPlan


def plan_drill(registration, issue_package, scenario):
    """Bind a failure mode at registration, without consuming any review."""
    issue_package = d.verify(canonical(issue_package.model_dump(mode="json")).encode())
    p = registration.body
    if register(issue_package, p.side, p.starting_cash_paise, p.max_loss_paise, p.entry_limit) != registration:
        raise ValueError("Drill registration or issue identity differs")
    body = DrillPlan(issue=issue_package, registration=registration, scenario=scenario, source=DRILL_SOURCE)
    return DrillPacket(id=digest([DRILL_PROTOCOL, body.model_dump(mode="json")]), body=body)


def drill_windows(issue):
    return issue.cutoff + d.LATENCY, issue.horizon + d.LATENCY


def staged_receipts(plan, review, cutoff):
    """Transform only elapsed source receipts with a fault pinned at issue."""
    p = plan.registration.body
    entry, exit_ = drill_windows(plan.issue.issue)
    audit, original, transformed = [], [], []
    for leg, receipts in zip(plan.issue.issue.terms.legs, review.receipts, strict=True):
        raw = tuple(sorted((q for q in receipts if q.received <= cutoff),
                           key=lambda q: (q.received, q.sequence)))
        original.append(raw)
        chosen = leg.instrument.side == p.side
        final = []
        for quote in raw:
            opening = exit_ if quote.event >= exit_ else entry
            scenario = plan.scenario
            outgoing = quote
            fault = None
            if chosen:
                if opening == entry and scenario == "entry_quote_lost":
                    outgoing, fault = None, "entry_quote_lost"
                if opening == exit_:
                    if scenario == "exit_bid_lost" or (scenario == "exit_bid_recovers"
                            and quote.received < exit_ + RECOVERY_AFTER):
                        outgoing = quote.model_copy(update={"bid": None, "bid_size": 0})
                        fault = "exit_bid_lost"
                    elif scenario == "exit_quote_stale":
                        fault = "exit_quote_delayed"
                        delivery = quote.received + FAULT_DELAY
                        outgoing = (None if delivery > min(cutoff, opening + d.WINDOW) else
                                    quote.model_copy(update={"received": delivery}))
                        if outgoing is None:
                            fault = "delayed_past_window"
            if outgoing is not None:
                final.append(outgoing)
            if chosen:
                reasons = (list(d.available(leg, outgoing, outgoing.received)) if outgoing is not None
                           else ["no_receipt_by_window_close"])
                audit.append(dict(window="entry" if opening == entry else "exit", sequence=quote.sequence,
                                  event=quote.event.isoformat(), source_received=quote.received.isoformat(),
                                  simulated_received=outgoing.received.isoformat() if outgoing else None,
                                  fault=fault, passes_book_checks=not reasons, quote_rejections=reasons))
        transformed.append(tuple(final))
    return tuple(original), tuple(transformed), audit


def build_checkpoint(packet, stage, review, previous=None):
    plan = packet.body
    p = plan.registration.body
    issue = plan.issue.issue
    opening, horizon = drill_windows(issue)
    cutoff = (issue.cutoff, opening + d.WINDOW, horizon + d.WINDOW)[STAGES.index(stage)]
    ledger = dict(status="entry_pending", events=[], open_lots=0, ending_cash_paise=p.starting_cash_paise,
                  realized_pnl_paise=None)
    audit, original = [], ()
    if stage != "issue":
        original, receipts, audit = staged_receipts(plan, review, cutoff)
        # score and the v1 one-lot ledger are reused rather than implementing a
        # second fill/account model. A staged review is not a published outcome.
        prefix = d.score(issue, receipts)
        result = rehearse(plan.registration, d.Package(id=d.key(d.REVIEW, prefix), issue=issue, review=prefix))["body"]
        ledger.update({key: result[key] for key in ledger})
        ledger["status"] = {"no_entry": "entry_expired",
                            "open_unpriced": "exit_pending" if stage == "entry" else "open_unpriced"}.get(
                                result["status"], result["status"])
    status = ledger["status"]
    reserved = (p.cost_reservation_paise if status == "entry_pending" else
                p.fee_paise_per_side if ledger["open_lots"] else 0)
    risk = (p.cost_reservation_paise if status == "entry_pending" else
            p.starting_cash_paise - ledger["ending_cash_paise"] + p.fee_paise_per_side
            if ledger["open_lots"] else 0)
    if reserved > ledger["ending_cash_paise"] or risk > p.max_loss_paise:
        raise ValueError("Rehearsal risk and cash reservation do not reconcile")
    body = dict(protocol=DRILL_PROTOCOL, source=DRILL_SOURCE, drill_id=packet.id, stage=stage,
                previous_checkpoint=previous, cutoff=cutoff.isoformat(), source_prefix_sha256=digest(
                    [[q.model_dump(mode="json") for q in side] for side in original]),
                receipts=audit, reserved_paise=reserved, gross_capital_at_risk_paise=risk,
                execution="disabled", signal="NO SIGNAL", paper_only=True, **ledger)
    return dict(id=digest(body), body=body)


def advance_drill(packet, stage, review_package=None, *, resume=None):
    """Recompute byte-identical checkpoints; accept only a valid non-future resume."""
    if stage not in STAGES or packet != plan_drill(packet.body.registration, packet.body.issue, packet.body.scenario):
        raise ValueError("Drill plan or installed source differs")
    target = STAGES.index(stage)
    review = None
    if target:
        if review_package is None:
            raise ValueError("An existing synthetic review is required for the requested stage")
        reviewed = d.verify(canonical(review_package.model_dump(mode="json")).encode())
        if reviewed.review is None or reviewed.issue != packet.body.issue.issue:
            raise ValueError("Mismatched immutable drill review")
        review = reviewed.review
    elif review_package is not None:
        raise ValueError("Do not provide future review evidence for an issue-stage checkpoint")
    checkpoints = []
    for name in STAGES[:target+1]:
        previous = checkpoints[-1]["id"] if checkpoints else None
        checkpoints.append(build_checkpoint(packet, name, review, previous))
    if resume is not None:
        if not any(earlier == resume for earlier in checkpoints):
            raise ValueError("Resume checkpoint differs, lies after target, or used a different receipt prefix")
    return checkpoints[-1]


def load_model(path, model):
    raw = load(path)
    value = model.model_validate_json(raw)
    if canonical(value.model_dump(mode="json")).encode() != raw:
        raise ValueError("Noncanonical " + model.__name__)
    return value


def load_checkpoint(path):
    raw = load(path)
    decoded = json.loads(raw)
    if not isinstance(decoded, dict) or canonical(decoded).encode() != raw:
        raise ValueError("Noncanonical drill checkpoint")
    return decoded


def load(path):
    with path.open("rb") as f:
        raw=f.read(128_001)
    if len(raw)>128000:
        raise ValueError("Oversized paper rehearsal input")
    return remove_record_terminator(raw)


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest="action",required=True)
    reg=commands.add_parser("register")
    reg.add_argument("issue",type=Path)
    reg.add_argument("--side",choices=("CE","PE"),required=True)
    reg.add_argument("--cash-paise",type=int,required=True)
    reg.add_argument("--risk-paise",type=int,required=True)
    reg.add_argument("--limit-inr",type=float,required=True)
    run=commands.add_parser("run")
    run.add_argument("registration",type=Path)
    run.add_argument("review",type=Path)
    drill=commands.add_parser("plan-drill")
    drill.add_argument("registration",type=Path)
    drill.add_argument("issue",type=Path)
    drill.add_argument("--scenario",choices=("baseline","entry_quote_lost","exit_bid_lost","exit_quote_stale","exit_bid_recovers"),required=True)
    advance=commands.add_parser("advance-drill")
    advance.add_argument("plan",type=Path)
    advance.add_argument("--stage",choices=STAGES,required=True)
    advance.add_argument("--review",type=Path)
    advance.add_argument("--resume",type=Path)
    args=parser.parse_args()
    try:
        if args.action=="register":
            result=register(d.verify(load(args.issue)),args.side,args.cash_paise,args.risk_paise,args.limit_inr)
            print(canonical(result.model_dump(mode="json")))
        elif args.action=="run":
            registered=load_model(args.registration,Registration)
            print(canonical(rehearse(registered,d.verify(load(args.review)))))
        elif args.action=="plan-drill":
            trained=plan_drill(load_model(args.registration,Registration),d.verify(load(args.issue)),args.scenario)
            print(canonical(trained.model_dump(mode="json")))
        else:
            review=d.verify(load(args.review)) if args.review else None
            resume=load_checkpoint(args.resume) if args.resume else None
            print(canonical(advance_drill(load_model(args.plan,DrillPacket),args.stage,review,resume=resume)))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__=="__main__":
    main()
