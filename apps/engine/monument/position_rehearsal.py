"""Synthetic one-lot position management on verified Monument replay evidence."""
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_CEILING
import json
from pathlib import Path

from pydantic import Field, model_validator

from data.index_chain import Digest, Record
from evidence.json_cli import remove_record_terminator
from evidence.storage import Store, canonical, digest
from monument import decisions as d, paper_rehearsal as p, tape
from monument.paper_rehearsal_journal import accounting_check

KIND = "monument_position_rehearsal_v1"
SOURCE = digest([p.DRILL_SOURCE, digest(Path(__file__).read_bytes())])
ENDPOINT = 1200
PRIORITY = ("RISK_EXIT", "AUTO_SQUARE_OFF", "HARD_SL", "TRAILING_SL", "BREAKEVEN_EXIT",
            "TIME_EXIT", "FORECAST_INVALIDATION", "TARGET_1")


class Policy(Record):
    hard_stop_ticks: int = Field(ge=1, le=1000)
    target_ticks: int | None = Field(default=None, ge=1, le=1000)
    trail_activation_ticks: int | None = Field(default=None, ge=1, le=1000)
    trail_distance_ticks: int | None = Field(default=None, ge=1, le=1000)
    breakeven_activation_ticks: int | None = Field(default=None, ge=1, le=1000)
    max_hold_seconds: int = Field(default=90, ge=1, le=900)
    squareoff_second: int | None = Field(default=None, ge=1, le=ENDPOINT)
    risk_exit_second: int | None = Field(default=None, ge=1, le=ENDPOINT)
    invalidation_second: int | None = Field(default=None, ge=1, le=ENDPOINT)
    bid_outage_start_second: int | None = Field(default=None, ge=31, le=ENDPOINT)
    bid_outage_seconds: int | None = Field(default=None, ge=1, le=ENDPOINT)

    @model_validator(mode="after")
    def paired(self):
        if (self.trail_activation_ticks is None) != (self.trail_distance_ticks is None):
            raise ValueError("Supply both trailing settings or neither")
        if (self.bid_outage_start_second is None) != (self.bid_outage_seconds is None):
            raise ValueError("Supply both outage settings or neither")
        return self


class Plan(Record):
    registration: p.Registration
    issue: d.Package
    policy: Policy
    source: Digest


class Packet(Record):
    id: Digest
    body: Plan


def freeze(registration, issue, policy):
    issue = d.verify(canonical(issue.model_dump(mode="json")).encode())
    r = registration.body
    if registration != p.register(issue, r.side, r.starting_cash_paise, r.max_loss_paise, r.entry_limit):
        raise ValueError("Position rehearsal requires an exact issue-only registration")
    body = Plan(registration=registration, issue=issue, policy=policy, source=SOURCE)
    return Packet(id=digest([KIND, body.model_dump(mode="json")]), body=body)


def chronos(packet, evidence, through_seconds):
    issue = packet.body.issue.issue
    if type(through_seconds) is not int or not 1 <= through_seconds <= ENDPOINT:
        raise ValueError("Virtual cutoff requires 1–1200 seconds after the issue")
    cut = issue.cutoff + timedelta(seconds=through_seconds)
    if cut > evidence.model.start + 60*d.MINUTE:
        raise ValueError("Position rehearsal cannot advance beyond the verified tape")
    entry_start = issue.cutoff + d.LATENCY
    return cut, tuple(tuple(q for j, sample in enumerate(evidence.samples)
                            if entry_start <= sample.event <= cut
                            for q in (d.quote_for(issue.terms, leg, sample, j*2+i),)
                            if q.received <= cut)
                      for i, leg in enumerate(issue.terms.legs))


def terminal_event(registration, entry_event, quote):
    """Add one exit row using the shared paper event schema and paise conversion."""
    r = registration.body
    fee = r.fee_paise_per_side
    values = dict(previous=entry_event["event_id"], sequence=2, clock=quote.received,
                  type="paper-exit", signed_lots=-1, premium=quote.bid, fee_paise=fee,
                  cash_after_paise=entry_event["cash_after_paise"] + p.paise(quote.bid, r.lot*r.multiplier) - fee,
                  quote_sequence=quote.sequence)
    return p.Event(**values, event_id=digest({**values, "clock": quote.received.isoformat()})).model_dump(mode="json")


def apply_policy(packet, receipts, cutoff):
    """Use only elapsed books; one intent, one later eligible bid, at most one exit."""
    plan = packet.body
    issue, policy, r = plan.issue.issue, plan.policy, plan.registration.body
    i = ("CE", "PE").index(r.side)
    leg = issue.terms.legs[i]
    tick = d.tick_of(leg)
    units = d.cash_quantity(leg)
    starting = r.starting_cash_paise
    fee = r.fee_paise_per_side
    qty_fee_ticks = int((Decimal(2*fee) / (100 * units * tick)).to_integral_value(rounding=ROUND_CEILING))
    opening = issue.cutoff + d.LATENCY
    close_entry_window = opening + d.WINDOW
    # The original one-lot ledger supplies the exact initial fill, risk bound,
    # lot units, fees and cash. Prevent exit receipts from entering that calculation.
    entry_receipts = tuple(tuple(q for q in side if opening <= q.event <= q.received <= min(close_entry_window, cutoff))
                           for side in receipts)
    prefix = d.score(issue, entry_receipts)
    opening_result = p.rehearse(plan.registration, d.Package(id=d.key(d.REVIEW, prefix), issue=issue, review=prefix))["body"]
    entry = prefix.outcomes[i].entry if opening_result["events"] else None
    timers = [(issue.cutoff + timedelta(seconds=seconds), tag) for seconds, tag in
              ((policy.risk_exit_second, "RISK_EXIT"), (policy.squareoff_second, "AUTO_SQUARE_OFF"),
               (policy.invalidation_second, "FORECAST_INVALIDATION")) if seconds is not None]
    timers.sort(key=lambda x: (x[0], PRIORITY.index(x[1])))
    first_gate = next(((t, tag) for t, tag in timers if t <= cutoff and (entry is None or t <= entry.received)), None)
    rows, reasons = [], []
    events = []
    intent, exit_book, stop, peak, low = None, None, None, None, None
    if not entry or first_gate is not None:
        status = ("entry_blocked" if first_gate else "entry_limit_exceeded"
                  if opening_result["status"] == "entry_limit_exceeded" else "entry_pending"
                  if cutoff < close_entry_window else "entry_expired")
        if first_gate:
            reasons.append(dict(clock=first_gate[0].isoformat(), tag=first_gate[1], action="block-entry"))
    else:
        events = opening_result["events"]
        status = "open"
        initial = int(Decimal(str(entry.ask)) / tick)
        stop = max(1, initial - policy.hard_stop_ticks)
        stop_tag = "HARD_SL"
        peak = low = int(Decimal(str(entry.bid)) / tick)
        timers.append((entry.received + timedelta(seconds=policy.max_hold_seconds), "TIME_EXIT"))
        timers.sort(key=lambda x: (x[0], PRIORITY.index(x[1])))
        latest_eligible = entry
        usable_latest = True
        reasons.append(dict(clock=entry.received.isoformat(), tag=stop_tag, action="initial-stop", stop_ticks=stop,
                            quote_sequence=entry.sequence))

        def request(when, candidates, quote=None):
            nonlocal intent
            if not candidates:
                return
            candidates = sorted(set(candidates), key=PRIORITY.index)
            if intent is None:
                intent = dict(tag=candidates[0], clock=when.isoformat(), eligible=(when+d.LATENCY).isoformat(),
                              other_due=candidates[1:], quote_sequence=quote.sequence if quote else None)
            else:
                reasons.append(dict(clock=when.isoformat(), tag=candidates[0], action="keep-pending-exit",
                                    other_due=candidates[1:], original=intent["tag"]))

        for q in sorted(receipts[i], key=lambda quote: (quote.received, quote.sequence)):
            if q.received > cutoff or (q.received, q.sequence) <= (entry.received, entry.sequence):
                continue
            while timers and timers[0][0] < q.received:
                due = timers[0][0]
                candidates = [tag for t, tag in timers if t == due]
                timers = [(t, tag) for t, tag in timers if t != due]
                request(due, candidates)
            elapsed = (q.received-issue.cutoff).total_seconds()
            if (policy.bid_outage_start_second is not None and policy.bid_outage_start_second <= elapsed <
                    policy.bid_outage_start_second + policy.bid_outage_seconds):
                q = q.model_copy(update={"bid": None, "bid_size": 0})
            failed = d.available(leg, q, q.received)
            usable_latest = not failed
            snapshot = dict(sequence=q.sequence, event=q.event.isoformat(), receipt=q.received.isoformat(),
                            bid=q.bid, quote_rejections=failed, stop_ticks_before=stop)
            rows.append(snapshot)
            candidates = [tag for t, tag in timers if t == q.received]
            timers = [(t, tag) for t, tag in timers if t != q.received]
            if not failed:
                bid = int(Decimal(str(q.bid)) / tick)
                peak, low = max(peak, bid), min(low, bid)
                if intent is None:
                    if bid <= stop:
                        candidates.append(stop_tag)
                    if policy.target_ticks is not None and bid >= initial + policy.target_ticks:
                        candidates.append("TARGET_1")
                latest_eligible = q
            request(q.received, candidates, q)
            if intent and not failed and q.event >= datetime.fromisoformat(intent["eligible"]):
                exit_book = q
                events = [*events, terminal_event(plan.registration, events[0], q)]
                status = "closed"
                break
            if intent or failed:
                continue
            new_stop, new_tag = stop, stop_tag
            if (policy.breakeven_activation_ticks is not None and
                bid >= initial + max(policy.breakeven_activation_ticks, qty_fee_ticks)
                and initial + qty_fee_ticks > new_stop):
                new_stop, new_tag = initial + qty_fee_ticks, "BREAKEVEN_EXIT"
            if (policy.trail_activation_ticks is not None and peak >= initial + policy.trail_activation_ticks
                and peak-policy.trail_distance_ticks > new_stop):
                new_stop, new_tag = peak-policy.trail_distance_ticks, "TRAILING_SL"
            if new_stop != stop:
                reasons.append(dict(clock=q.received.isoformat(), tag=new_tag, action="tighten-stop",
                                    previous_ticks=stop, stop_ticks=new_stop, quote_sequence=q.sequence))
                stop, stop_tag = new_stop, new_tag
        if exit_book is None:
            while timers and timers[0][0] <= cutoff:
                due = timers[0][0]
                request(due, [tag for t, tag in timers if t == due])
                timers = [(t, tag) for t, tag in timers if t != due]
            status = "exit_pending" if intent else "open"
        if exit_book is None and (not usable_latest or cutoff-latest_eligible.event > d.RECEIPT_AGE):
            latest_eligible = None
    cash = events[-1]["cash_after_paise"] if events else starting
    open_lots = 1 if len(events) == 1 else 0
    reserved = r.cost_reservation_paise if status == "entry_pending" else fee if open_lots else 0
    capital = reserved if not open_lots else starting-cash+reserved
    realized = cash-starting if not open_lots and status != "entry_pending" else None
    ledger = dict(stage="issue" if status == "entry_pending" else "exit", status=status,
                  execution="disabled", signal="NO SIGNAL", cutoff=cutoff.isoformat(), events=events,
                  ending_cash_paise=cash, open_lots=open_lots, reserved_paise=reserved,
                  gross_capital_at_risk_paise=capital, realized_pnl_paise=realized)
    # The durable journal's independent reconciliation checks this event ledger
    # before any new artifact can be published. There is no second cash account.
    accounting_check(packet, dict(id=digest(ledger), body=ledger))
    if events and entry and first_gate is None:
        pnl_at = lambda premium: p.paise(premium, units)-p.paise(entry.ask, units)-2*fee
        mfe, mae = pnl_at(peak*tick), pnl_at(low*tick)
        unrealized = pnl_at(latest_eligible.bid) if open_lots and latest_eligible else None
    else:
        mfe = mae = unrealized = None
    return dict(ledger=ledger, exit_intent=intent,
                completed_exit_tag=intent["tag"] if exit_book is not None else None,
                option_units=units, fee_break_even_ticks=qty_fee_ticks, stop_ticks=stop, peak_bid_ticks=peak,
                trough_bid_ticks=low, mfe_net_paise=mfe, mae_net_paise=mae, unrealized_net_paise=unrealized,
                observations=rows, transitions=reasons)


def simulate(packet, scenario, through_seconds):
    if packet != freeze(packet.body.registration, packet.body.issue, packet.body.policy):
        raise ValueError("Managed rehearsal plan or installed source differs")
    scenario = tape.verified(canonical(scenario.model_dump(mode="json")).encode())
    if d.observed_issue(scenario.body, packet.body.issue.issue.minute) != packet.body.issue.issue:
        raise ValueError("Position management tape is not the frozen issue's observed prefix")
    cutoff, receipts = chronos(packet, scenario.body, through_seconds)
    result = apply_policy(packet, receipts, cutoff)
    body = dict(plan=packet.model_dump(mode="json"), tape=scenario.id, through_seconds=through_seconds,
                mode="synthetic-offline-paper", execution="disabled", signal="NO SIGNAL", result=result)
    return dict(id=digest(dict(kind=KIND, body=body)), body=body)


def load_tape(path):
    with path.open("rb") as stream:
        raw = stream.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Oversized synthetic tape")
    return tape.verified(remove_record_terminator(raw))


def verify(path, scenario):
    raw = p.load(path)
    saved = json.loads(raw)
    if raw != canonical(saved).encode():
        raise ValueError("Noncanonical managed position export")
    body = saved["body"]
    computed = simulate(Packet.model_validate_json(canonical(body["plan"])), scenario, body["through_seconds"])
    if canonical(saved) != canonical(computed):
        raise ValueError("Managed position replay differs")
    return dict(id=saved["id"], verified=True, execution="disabled")


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    plan = commands.add_parser("plan")
    for name in ("registration", "issue", "policy"):
        plan.add_argument(name, type=Path)
    run = commands.add_parser("run")
    for name in ("plan", "tape"):
        run.add_argument(name, type=Path)
    run.add_argument("--through-seconds", required=True, type=int)
    run.add_argument("--archive-root", type=Path)
    check = commands.add_parser("verify")
    for name in ("file", "tape"):
        check.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        if args.action == "plan":
            result = freeze(p.load_model(args.registration, p.Registration), d.verify(p.load(args.issue)),
                            Policy.model_validate_json(p.load(args.policy))).model_dump(mode="json")
        elif args.action == "run":
            result = simulate(p.load_model(args.plan, Packet), load_tape(args.tape), args.through_seconds)
            if args.archive_root is not None and Store(args.archive_root).put(KIND, result["body"]) != result["id"]:
                raise ValueError("Position artifact identity differs")
        else:
            result = verify(args.file, load_tape(args.tape))
        print(canonical(result))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
