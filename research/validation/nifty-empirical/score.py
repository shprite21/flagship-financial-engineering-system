"""Reconcile declared synthetic scenario outcomes on an exact NIFTY common-origin plan."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from decimal import Decimal, localcontext, ROUND_HALF_EVEN
from hashlib import sha256
from pathlib import Path

from plan import (MAX_BYTES, MAX_COVERAGE_SHARDS, MAX_COVERAGE_TOTAL, bounded_read,
                  build, canonical, digest, hash_id, read_object, remove_record_terminator, shape, stamp)

STATUSES = ("no_trade", "nonfill", "unpriced", "filled")
PARTITIONS = ("development", "sealed", "forward_shadow", "unassigned")
MAX_ABS_PAISE = 100_000_000


def _rupees(total_paise, count=1):
    with localcontext() as c:
        c.prec = 40
        c.rounding = ROUND_HALF_EVEN
        return format((Decimal(total_paise) / Decimal(100 * count)).quantize(Decimal("0.000001")), "f")


def _rows(raw, planned):
    obj = read_object(raw)
    shape(obj, "classification plan_id synthetic_source_sha256 partition horizon rows", "synthetic outcomes")
    if (obj["classification"] != "synthetic-fixture-outcomes" or hash_id(obj["plan_id"]) != planned["id"]
            or planned["body"]["classification"] != "synthetic-fixture"):
        raise ValueError("Outcomes must be labeled synthetic and match the exact synthetic plan")
    if type(obj["horizon"]) is not int or obj["partition"] not in PARTITIONS:
        raise ValueError("Invalid common-origin cohort")
    body = planned["body"]
    hash_id(obj["synthetic_source_sha256"])
    selection = next((x for x in body["coverage"] if x["partition"] == obj["partition"]
                      and x["horizon"] == obj["horizon"]), None)
    if selection is None:
        raise ValueError("Common-origin cohort is absent from the plan")
    wanted = set(selection["option_common_origin_ids"])
    scope = {o["id"]: o for o in body["origins"] if o["id"] in wanted}
    if len(scope) != len(wanted):
        raise ValueError("Plan omits a common origin")
    arms = list(body["protocol"]["option_arms"])
    scenarios = [x["case"] for x in body["protocol"]["accounting"]["stress"]]
    rows = obj["rows"]
    if not isinstance(rows, list) or len(rows) > len(scope) * len(arms) * len(scenarios):
        raise ValueError("Outcome rows exceed the exact common-origin grid")
    values = defaultdict(dict)
    names = set()
    for row in rows:
        shape(row, "origin arm scenario status net_pnl_paise recorded_at", "synthetic scenario outcome")
        origin, arm, scenario, status = (row[k] for k in ("origin", "arm", "scenario", "status"))
        key = (origin, arm, scenario)
        if (origin not in scope or arm not in arms or scenario not in scenarios or status not in STATUSES or key in names
                or stamp(row["recorded_at"]) < stamp(scope[origin]["exit_receipt_deadline"])):
            raise ValueError("Outside, duplicate or prematurely recorded outcome")
        names.add(key)
        pnl = row["net_pnl_paise"]
        if status == "unpriced":
            allowed = pnl is None
        else:
            allowed = (type(pnl) is int and abs(pnl) <= MAX_ABS_PAISE
                       and (pnl == 0 if status == "no_trade" else pnl <= 0 if status == "nonfill" else True))
        if not allowed or (arm == "no_trade" and status != "no_trade"):
            raise ValueError("Invalid no-trade, unpriced, nonfill or numeric outcome")
        values[scenario, arm][origin] = (status, pnl)
    return obj, selection, scope, arms, scenarios, values


def summarize(raw, planned):
    declaration, selection, scope, arms, scenarios, values = _rows(raw, planned)
    required = len(scope)
    modeled = []
    for scenario in scenarios:
        for arm in arms:
            arm_values = values[scenario, arm]
            counts = Counter(status for status, _ in arm_values.values())
            missing = required - len(arm_values)
            ready = bool(required) and not (missing or counts["unpriced"])
            net = sum(pnl for _, pnl in arm_values.values()) if ready else None
            modeled.append(dict(
                scenario=scenario, arm=arm, expected=required, explicit_outcomes=len(arm_values), missing=missing,
                **{status:counts[status] for status in STATUSES},
                net_inr=_rupees(net) if net is not None else None,
                net_inr_per_common_origin=_rupees(net, required) if net is not None else None,
                reason=None if ready else "unpriced_outcome" if counts["unpriced"] else "missing_outcomes"
                if missing else "no_common_origins",
            ))
    paired = []
    for scenario in scenarios:
        for arm in arms:
            for control in ("no_trade","locked_atm_momentum"):
                if arm == control or arm == "no_trade":
                    continue
                candidate, baseline = values[scenario,arm], values[scenario,control]
                both = candidate.keys() & baseline.keys()
                priced = sorted(k for k in both if candidate[k][1] is not None and baseline[k][1] is not None)
                ready = bool(required) and len(priced) == required
                delta = sum(candidate[k][1] - baseline[k][1] for k in priced) if ready else None
                paired.append(dict(
                    scenario=scenario, candidate=arm, control=control, common_opportunities=required,
                    matched_explicit=len(both), matched_priced=len(priced),
                    delta_net_inr_per_common_origin=_rupees(delta,required) if delta is not None else None,
                    reason=None if ready else "empty_or_incomplete_common_denominator",
                ))
    body = dict(
        schema_version=1, classification="synthetic-outcome-reconciliation",
        plan_id=planned["id"], protocol_id=planned["body"]["protocol_id"],
        source_sha256=sha256(Path(__file__).read_bytes()).hexdigest(), outcomes_sha256=sha256(raw).hexdigest(),
        synthetic_source_sha256=declaration["synthetic_source_sha256"], partition=declaration["partition"],
        horizon=declaration["horizon"], common_opportunities=required, scheduled=selection["scheduled"],
        summaries=modeled, paired_net_inr=paired, execution="disabled", signal="NO SIGNAL", promotion=False,
        limitations=["Declared synthetic statuses and net amounts, not quote or fill verification.",
                     "Nonfill costs are explicit; exposed unpriced rows prohibit a point estimate rather than counting zero.",
                     "No empirical inference, confidence interval, calibration or trading authorization."],
    )
    return dict(id=digest(dict(kind="nifty_synthetic_outcome_reconciliation_v1",body=body)),body=body)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("calendar",type=Path)
    parser.add_argument("plan",type=Path)
    parser.add_argument("outcomes",type=Path)
    parser.add_argument("--coverage",type=Path,action="append")
    args = parser.parse_args(argv)
    try:
        if len(args.coverage or ()) > MAX_COVERAGE_SHARDS:
            raise ValueError("Coverage shard count outside bounds")
        total, shards = 0,[]
        for p in args.coverage or ():
            raw = bounded_read(p)
            total += len(raw)
            if not 0 < len(raw) <= MAX_BYTES or total > MAX_COVERAGE_TOTAL:
                raise ValueError("Coverage shard or aggregate byte limit exceeded")
            shards.append(raw)
        exact = build(bounded_read(args.calendar),shards or None)
        if remove_record_terminator(bounded_read(args.plan)) != canonical(exact).encode():
            raise ValueError("Supplied plan differs from the reconstructed manifest")
        result = summarize(bounded_read(args.outcomes), exact)
    except (OSError,ValueError,TypeError) as exc:
        parser.error(str(exc))
    print(canonical(result))


if __name__ == "__main__":
    main()
