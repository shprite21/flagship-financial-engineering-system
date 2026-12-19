"""Reproduce the paired 15-minute comparison on the published synthetic tapes only."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_EVEN
from hashlib import sha256
from pathlib import Path
import sys

ENGINE = Path(__file__).resolve().parents[3] / "apps" / "engine"
sys.path.insert(0, str(ENGINE))
from data.synthetic_chain import SyntheticChain
from evidence.json_cli import remove_record_terminator
from evidence.storage import canonical, digest
from monument import decisions, snapshots, tape
from plan import read_object, RULES

VERSION = 1
# Freeze the full family before computing any result. Do not choose favorable
# strikes, minutes, latency or policy after seeing the replay.
DESIGN = {
    "cycles": ["weekly", "monthly"],
    "latencies": ["regular", "delayed"],
    "fixture_scenario": "fresh",
    "origins": list(range(21,45)),
    "horizon_minutes": 15,
    "contract_rule": "Closest strike to frozen chain reference spot; exact ties lower; matched CE/PE",
    "arms": ["no_trade", "spot_only_drift", "illustrative_quote_gate"],
    "comparison": "Same opportunity denominator; scenario-mean gate minus spot-only and no-trade",
    "funding": "Independent one-lot trial each origin, not a reinvested or concurrently executable account",
}


def _currency(paise):
    return format(Decimal(paise) / 100, ".2f")


def _paise(rupees):
    return int((Decimal(str(rupees)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def quote_pnl(entry_ask, exit_bid, cash_quantity, tick, fee_paise_per_side, ticks_each_side):
    """Independent Decimal audit of the engine's printed fill arithmetic."""
    gross = (Decimal(str(exit_bid)) - Decimal(str(entry_ask))) * cash_quantity * 100
    net = gross - 2 * fee_paise_per_side
    stressed = net - 2 * Decimal(str(tick)) * ticks_each_side * cash_quantity * 100
    return tuple(int(v.quantize(Decimal(1), rounding=ROUND_HALF_EVEN)) for v in (net, stressed))


def _case(cycle, latency):
    body = snapshots.compute(SyntheticChain().snapshot(cycle, DESIGN["fixture_scenario"]))
    anchor = snapshots.Package(id=decisions.key(snapshots.KIND,body),body=body)
    chain = body.result
    call = min((row.instrument for row in chain.legs if row.instrument.side=="CE"),
               key=lambda inst:(abs(inst.strike-chain.spot.value),inst.strike))
    return tape.compute(anchor, tape.Request(anchor=anchor.id,contract=call.contract,latency=latency))


def _outcome(issue, review, selection):
    if selection == "ABSTAIN":
        return dict(side=selection,status="abstained",base_paise=0,stress_paise=0)
    leg, result = next((a,b) for a,b in zip(issue.terms.legs,review.outcomes,strict=True)
                       if b.side==selection)
    if result.status == "no_entry":
        return dict(side=selection,status="no_entry",base_paise=0,stress_paise=0)
    if result.status == "unpriced_exit":
        return dict(side=selection,status="unpriced",base_paise=None,stress_paise=None)
    if result.status != "matured" or result.entry is None or result.exit is None:
        raise ValueError("Policy chose an ineligible or invalid fixture outcome")
    entry, exit = result.entry,result.exit
    if not (issue.cutoff < entry.event <= entry.received < issue.horizon
            < exit.event <= exit.received <= review.through):
        raise ValueError("Receipt chronology failed independent audit")
    base,stress = quote_pnl(entry.ask,exit.bid,leg.instrument.lot*leg.instrument.multiplier,
                            leg.instrument.tick,issue.fee_paise_per_side,issue.stress_ticks_per_side)
    if (base,stress) != (_paise(result.net_inr),_paise(result.stressed_inr)):
        raise ValueError("Fixture P&L failed Decimal audit")
    return dict(side=selection,status="modeled_round_trip",base_paise=base,stress_paise=stress,
                entry_received=entry.received.isoformat(),exit_received=exit.received.isoformat(),
                entry_sequence=entry.sequence,exit_sequence=exit.sequence)


def _compare(rows):
    pairs = []
    arm_stats = []
    for arm in DESIGN["arms"]:
        x = [r["arms"][arm] for r in rows]
        counts = Counter(o["status"] for o in x)
        arm_stats.append(dict(arm=arm,opportunities=len(rows),
                              statuses={k:counts[k] for k in ("abstained","no_entry","unpriced","modeled_round_trip")},
                              base_net_inr=_currency(sum(o["base_paise"] for o in x))
                              if rows and not counts["unpriced"] else None,
                              stress_net_inr=_currency(sum(o["stress_paise"] for o in x))
                              if rows and not counts["unpriced"] else None))
    for control in ("spot_only_drift","no_trade"):
        for basis in ("base_paise","stress_paise"):
            outcomes = [(r["arms"]["illustrative_quote_gate"][basis],r["arms"][control][basis]) for r in rows]
            matched = [(a,b) for a,b in outcomes if a is not None and b is not None]
            total = sum(a-b for a,b in matched) if matched and len(matched)==len(outcomes) else None
            pairs.append(dict(candidate="illustrative_quote_gate",control=control,scenario=basis.split("_")[0],
                              opportunities=len(rows),priced_or_explicit_zero=len(matched),
                              paired_net_inr=_currency(total) if total is not None else None,
                              mean_net_inr_per_opportunity=(
                                  format(Decimal(total)/(100*len(outcomes)), ".6f")
                                  if total is not None else None)))
    return dict(arms=arm_stats,pairs=pairs)


def _path(evidence, cycle, latency, timing):
    tape_hash = decisions.key(tape.KIND,evidence)
    frozen = tuple(decisions.observed_issue(evidence,i) for i in DESIGN["origins"])
    rows, nonoverlap, previous_exit = [],0,None
    compatible = dict.fromkeys((x["case"] for x in timing["stress"]),0)
    for issue in frozen:
        report = decisions.observed_review(issue,evidence)
        package = decisions.Package(id=decisions.key(decisions.REVIEW,report),issue=issue,review=report)
        decisions.verify(canonical(package.model_dump(mode="json")).encode())
        if previous_exit is None or issue.cutoff>=previous_exit:
            previous_exit=report.through
            nonoverlap+=1
        rows.append(dict(minute=issue.minute,cutoff=issue.cutoff.isoformat(),target=issue.horizon.isoformat(),
                         issue_id=report.issue_id,review_id=package.id,
                         candidates={x.side:dict(status=x.status,reasons=c.reasons)
                                     for x,c in zip(report.outcomes,issue.legs,strict=True)},
                         arms={
                             "no_trade":_outcome(issue,report,"ABSTAIN"),
                             "spot_only_drift":_outcome(issue,report,issue.spot_only),
                             "illustrative_quote_gate":_outcome(issue,report,issue.illustrative_choice)
                         }))
        for cost in timing["stress"]:
            opens = issue.horizon + timedelta(seconds=cost["receipt_lag_seconds"])
            closes = opens + timedelta(seconds=timing["exit_max_wait_seconds"])
            # Timing compatibility only. This is not a quote-admission or fill assertion.
            compatible[cost["case"]] += any(
                opens<=max(s.spot.received,s.CE.received,s.PE.received)<=closes for s in evidence.samples)
    paired_spot_identity = digest([r.spot.value for r in evidence.samples])
    return dict(cycle=cycle,latency=latency,strike=evidence.model.strike,tape=tape_hash,
                shared_spot_seed=evidence.model.seed,spot_path_sha256=paired_spot_identity,
                disjoint_native_receipt_windows=nonoverlap,opportunities=rows,
                empirical_exit_windows_with_any_simultaneous_tape_marks=compatible,
                summary=_compare(rows))


def run():
    protocol = read_object(RULES.read_bytes())
    fixtures = [_path(_case(c,l),c,l,protocol["accounting"]) for c in DESIGN["cycles"] for l in DESIGN["latencies"]]
    distinct = len({f["spot_path_sha256"] for f in fixtures})
    rows = [r for f in fixtures for r in f["opportunities"]]
    body = dict(version=VERSION,source_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                classification="published-synthetic-tape-paired-mechanics-only",execution="disabled",signal="NO SIGNAL",
                design=DESIGN,design_id=digest(DESIGN),empirical_protocol_reference=digest(protocol),
                distinct_spot_paths=distinct,native_opportunities=len(rows),fixtures=fixtures,
                pooled_descriptive_mechanics=_compare(rows),
                inference=dict(confidence_interval=None, p_value=None,
                               reason="Correlated synthetic repeats and overlapping origins are not independent market observations."),
                limitations=["Native synthetic replay uses 250 ms lag, 30 s wait, flat fees and one-tick each-side stress.",
                             "The empirical study uses different timing and costs. No native synthetic outcomes are counted toward its gates.",
                             "The quote gate is illustrative, not a calibrated probability, real fill, or trading edge."])
    return dict(id=digest(dict(kind="nifty_fixture_pairing_v1",body=body)),body=body)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify",type=Path,metavar="ARTIFACT")
    args=parser.parse_args(argv)
    try:
        result=run()
        if args.verify:
            with args.verify.open("rb") as stream:
                raw = stream.read(1_000_001)
            if len(raw) > 1_000_000 or remove_record_terminator(raw) != canonical(result).encode():
                raise ValueError("Recomputed paired fixture artifact differs")
    except (OSError,TypeError,ValueError) as e:
        parser.error(str(e))
    print(canonical(result))


if __name__=="__main__":
    main()
