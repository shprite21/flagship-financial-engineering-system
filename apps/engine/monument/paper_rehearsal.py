"""Isolated, one-lot synthetic paper rehearsal of an already frozen decision."""
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
import json
from pathlib import Path
from typing import Literal

from pydantic import Field

from data.index_chain import Digest, Instant, Record
from evidence.storage import canonical, digest
from monument import decisions as d

PROTOCOL = "monument_offline_paper_rehearsal_v1"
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


def load(path):
    with path.open("rb") as f:
        raw=f.read(128_001)
    if len(raw)>128000:
        raise ValueError("Oversized paper rehearsal input")
    return raw.removesuffix(b"\n")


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
    args=parser.parse_args()
    try:
        if args.action=="register":
            result=register(d.verify(load(args.issue)),args.side,args.cash_paise,args.risk_paise,args.limit_inr)
            print(canonical(result.model_dump(mode="json")))
        else:
            raw=load(args.registration)
            registered=Registration.model_validate_json(raw)
            if canonical(registered.model_dump(mode="json")).encode()!=raw:
                raise ValueError("Noncanonical registration")
            print(canonical(rehearse(registered,d.verify(load(args.review)))))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__=="__main__":
    main()
