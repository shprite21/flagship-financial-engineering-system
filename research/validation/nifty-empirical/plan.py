"""Freeze a schedule and declared coverage for the intraday empirical NIFTY proposal."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ENGINE = Path(__file__).resolve().parents[3] / "apps" / "engine"
sys.path.insert(0, str(ENGINE))
from evidence.json_cli import remove_record_terminator
from evidence.storage import canonical, digest
from qresearch.research_validation import chronological_folds

RULES = Path(__file__).with_name("protocol-v1.json")
MAX_BYTES = 24_000_000
MAX_COVERAGE_SHARDS = 8
MAX_COVERAGE_TOTAL = 128_000_000
MAX_SESSIONS = 500
HEX = re.compile(r"[0-9a-f]{64}\Z")
IST = timezone(timedelta(hours=5, minutes=30))


def read_object(raw):
    def unique(items):
        d = {}
        for k, v in items:
            if k in d:
                raise ValueError(f"Duplicate JSON key: {k}")
            d[k] = v
        return d
    def invalid(value):
        raise ValueError(f"Nonfinite JSON constant: {value}")
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversized planning input")
    o = json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)
    if not isinstance(o, dict):
        raise ValueError("Expected a JSON object")
    return o


def shape(obj, fields, kind):
    if not isinstance(obj, dict) or set(obj) != set(fields.split()):
        raise ValueError(f"Invalid {kind} fields")


def hash_id(value):
    if type(value) is not str or not HEX.fullmatch(value):
        raise ValueError("Expected a lowercase SHA-256 reference")
    return value


def stamp(value):
    if type(value) is not str or not value.endswith("Z"):
        raise ValueError("Expected an explicit UTC timestamp ending in Z")
    result = datetime.fromisoformat(value[:-1] + "+00:00")
    if result.tzinfo != timezone.utc or time_text(result) != value:
        raise ValueError("Expected canonical UTC timestamp")
    return result


def time_text(t):
    return t.isoformat().replace("+00:00", "Z")


def choose_groups(session_count, partition):
    # This study never bridges an intraday session. Reserve one extra guard
    # session at each split boundary, in addition to the explicit embargo.
    gap = partition["label_guard"] + partition["embargo"]
    shadow_start = session_count - partition["forward_shadow"]
    sealed_end = shadow_start - gap
    sealed_start = sealed_end - partition["sealed"]
    dev_stop = sealed_start - gap
    dev_folds = []
    if dev_stop >= 0:
        proposed = chronological_folds(dev_stop, partition["train"], partition["validation"], partition["test"],
                                       label_horizon=partition["label_guard"], embargo=partition["embargo"])
        dev_folds = [f for f in proposed if f["test"].stop - f["test"].start == partition["test"]]
    if len(dev_folds) < partition["minimum_development_folds"]:
        return {"reason": "insufficient_sessions_for_complete_development_sealed_and_forward_windows",
                "folds": [], "segments": {"unassigned": (0, session_count)}}
    return dict(reason=None, folds=dev_folds,
                segments={"development": (0, dev_stop), "development_embargo": (dev_stop, sealed_start),
                          "sealed": (sealed_start, sealed_end), "shadow_embargo": (sealed_end, shadow_start),
                          "forward_shadow": (shadow_start, session_count)})


def parse_calendar(raw, protocol):
    manifest = read_object(raw)
    shape(manifest, "classification venue calendar_source_sha256 registered_at sessions", "calendar manifest")
    if manifest["classification"] not in ("synthetic-fixture", "operator-declared-calendar") or manifest["venue"] != protocol["venue"]:
        raise ValueError("Unknown calendar scope or venue")
    hash_id(manifest["calendar_source_sha256"])
    registered = stamp(manifest["registered_at"])
    items = manifest["sessions"]
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_SESSIONS:
        raise ValueError("Supply between one and 500 explicit sessions")
    sessions = []
    for row in items:
        shape(row, "session open close", "calendar session")
        a, b = stamp(row["open"]), stamp(row["close"])
        d = date.fromisoformat(row["session"])
        length = (b - a).total_seconds()
        if (row["session"] != d.isoformat() or d.year < 2000 or a.astimezone(IST).date() != d
                or b.astimezone(IST).date() != d or a.second or b.second or a.microsecond or b.microsecond
                or not 1800 <= length <= 28800 or (sessions and a <= sessions[-1]["end"])):
            raise ValueError("Noncanonical, overlapping or out-of-venue-day sessions")
        sessions.append(dict(session=row["session"], start=a, end=b))
    if len({s["session"] for s in sessions}) != len(sessions):
        raise ValueError("Exactly one explicit session per venue day")
    return manifest, registered, sessions


def clocks(sessions, protocol, protocol_id, intervals):
    result = []
    costs = protocol["accounting"]
    exit_buffer = timedelta(seconds=costs["exit_max_wait_seconds"] +
                            max(x["receipt_lag_seconds"] for x in costs["stress"]))
    min_horizon = timedelta(minutes=min(protocol["horizons_minutes"]))
    labels = {j: key for key, (a,b) in intervals.items() for j in range(a,b)}
    for i, session in enumerate(sessions):
        cur = session["start"] + timedelta(minutes=protocol["warmup_minutes"])
        step = timedelta(minutes=protocol["origin_minutes"])
        end = session["end"]
        while cur + min_horizon + exit_buffer < end:
            for h in protocol["horizons_minutes"]:
                due = cur + timedelta(minutes=h)
                deadline = due + exit_buffer
                if deadline < end:
                    body = dict(session=session["session"], issued=time_text(cur), due=time_text(due), horizon=h,
                                exit_receipt_deadline=time_text(deadline))
                    result.append(dict(id=digest(dict(protocol=protocol_id, **body)), **body,
                                       partition=labels[i]))
            cur += step
    return result


def coverage_shards(raw):
    if raw is None:
        return ()
    if isinstance(raw, bytes):
        raw = (raw,)
    if not isinstance(raw, (tuple, list)) or not 1 <= len(raw) <= MAX_COVERAGE_SHARDS:
        raise ValueError("Coverage shard count outside bounds")
    if any(not isinstance(x, bytes) or not 0 < len(x) <= MAX_BYTES for x in raw) or (
            sum(map(len, raw)) > MAX_COVERAGE_TOTAL):
        raise ValueError("Coverage shard or aggregate byte limit exceeded")
    return tuple(sorted((sha256(x).hexdigest(), x) for x in raw))


def parse_receipts(shards, origins, groups):
    if not shards:
        return {}
    by_id = {o["id"]: o for o in origins}
    receipts = defaultdict(set)
    seen = 0
    for _, raw in shards:
        manifest = read_object(raw)
        shape(manifest, "receipts", "coverage manifest")
        rows = manifest["receipts"]
        if not isinstance(rows, list) or seen + len(rows) > len(origins) * len(groups):
            raise ValueError("Unreasonable aggregate receipt count")
        seen += len(rows)
        for row in rows:
            shape(row, "origin family available_utc evidence_sha256", "coverage receipt")
            hash_id(row["evidence_sha256"])
            oid, group = hash_id(row["origin"]), row["family"]
            if (oid not in by_id or group not in groups or group in receipts[oid]
                    or stamp(row["available_utc"]) > stamp(by_id[oid]["issued"])):
                raise ValueError("Unknown, duplicate or future coverage receipt")
            receipts[oid].add(group)
    return receipts


def coverage_report(origins, receipts, protocol):
    rows = []
    arms = protocol["feature_arms"] | protocol["option_arms"]
    market = list(protocol["feature_arms"])
    execution = list(protocol["option_arms"])
    for stage in dict.fromkeys(r["partition"] for r in origins):
        for h in protocol["horizons_minutes"]:
            applicable = [r for r in origins if r["partition"] == stage and r["horizon"] == h]
            counts = dict.fromkeys(arms, 0)
            full, options = [], []
            feature_days, option_days = set(), set()
            for row in applicable:
                have = receipts.get(row["id"], set())
                eligible = {k for k, terms in arms.items() if set(terms).issubset(have)}
                for k in eligible:
                    counts[k] += 1
                if all(k in eligible for k in market):
                    full.append(row["id"])
                    feature_days.add(row["session"])
                if all(k in eligible for k in execution):
                    options.append(row["id"])
                    option_days.add(row["session"])
            rows.append(dict(partition=stage, horizon=h, scheduled=len(applicable),
                             arm_maximal_count=counts, feature_common_origin_ids=full,
                             option_common_origin_ids=options, feature_common_sessions=len(feature_days),
                             option_common_sessions=len(option_days)))
    return rows


def gate_status(groups, coverage, protocol):
    if groups["reason"] is not None:
        return [groups["reason"], "no_outcomes_in_manifest", "no_independent_shadow_evidence"]
    limits = protocol["evidence_thresholds"]
    reasons = []
    by = {(r["partition"],r["horizon"]):r for r in coverage}
    for h in protocol["horizons_minutes"]:
        r = by.get(("sealed",h))
        if (r is None or not r["scheduled"] or r["option_common_sessions"] < limits["sealed_min_common_sessions"]
                or len(r["option_common_origin_ids"])/r["scheduled"] < limits["sealed_min_common_fraction"]):
            reasons.append(f"insufficient_declared_common_option_coverage_{h}m")
    return [*reasons, "rights_and_receipt_truth_not_verified_by_planner", "no_outcomes_in_manifest",
            "no_independent_shadow_evidence"]


def build(raw, receipt_raw=None):
    protocol_bytes = RULES.read_bytes()
    protocol = read_object(protocol_bytes)
    protocol_id = digest(dict(kind="nifty_empirical_protocol_v1", body=protocol))
    source, registered, sessions = parse_calendar(raw, protocol)
    groups = choose_groups(len(sessions), protocol["partition"])
    if groups["reason"] is None and source["classification"] == "operator-declared-calendar":
        sealed_index = groups["segments"]["sealed"][0]
        if registered >= sessions[sealed_index]["start"]:
            raise ValueError("Register before the first sealed session opens")
    origins = clocks(sessions, protocol, protocol_id, groups["segments"])
    all_families = {name for arms in (protocol["feature_arms"],protocol["option_arms"]) for values in arms.values()
                    for name in values}
    shards = coverage_shards(receipt_raw)
    receipts = parse_receipts(shards, origins, all_families)
    counts = coverage_report(origins, receipts, protocol)
    days = [s["session"] for s in sessions]
    def span(start, stop):
        return dict(start_index=start, end_index_exclusive=stop, sessions=stop-start,
                    first=days[start] if stop > start else None, last=days[stop-1] if stop > start else None)
    inputs = dict(calendar_sha256=sha256(raw).hexdigest(), calendar_reference=source["calendar_source_sha256"],
                  receipts_sha256=shards[0][0] if len(shards) == 1 else None, registered_at=time_text(registered))
    if len(shards) > 1:
        inputs["receipt_shards_sha256"] = [key for key, _ in shards]
    body = dict(schema_version=1, classification=source["classification"], execution="disabled", signal="NO SIGNAL",
                protocol_id=protocol_id, protocol_sha256=sha256(protocol_bytes).hexdigest(),
                source_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                chronology_sha256=sha256((ENGINE / "qresearch/research_validation.py").read_bytes()).hexdigest(),
                inputs=inputs,
                groups={k:span(*values) for k,values in groups["segments"].items()},
                folds=[{k:span(v.start,v.stop) for k,v in fold.items()} for fold in groups["folds"]],
                coverage=counts, origins=origins, empirical_evidence="INSUFFICIENT",
                blockers=gate_status(groups, counts, protocol),
                protocol=protocol,
                limitations=["Declared feature availability is not independently proven or a test outcome.",
                             "No observed prices, labels, trained parameters, fills, P&L or promotion in this manifest.",
                             "Intraday horizons only; session/expiry horizons require a separate protocol."])
    return dict(id=digest(dict(kind="nifty_empirical_plan_v1", body=body)), body=body)


def bounded_read(path):
    with path.open("rb") as f:
        return f.read(MAX_BYTES + 1)


def synthetic_calendar(count=356):
    """Mechanics fixture only: fictional weekdays, never a verified exchange calendar."""
    start = date(2024, 1, 1)
    days = []
    for delta in range(count * 2):
        current = start + timedelta(days=delta)
        if current.weekday() < 5:
            day = current.isoformat()
            days.append(dict(session=day, open=day+"T03:45:00Z", close=day+"T10:00:00Z"))
            if len(days) == count:
                break
    return dict(classification="synthetic-fixture", venue="XNSE",
                calendar_source_sha256=digest("fixed-fictional-weekdays-v1"),
                registered_at="2023-12-31T00:00:00Z", sessions=days)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("calendar", type=Path, nargs="?")
    parser.add_argument("--example-calendar", action="store_true")
    parser.add_argument("--coverage", type=Path, action="append")
    parser.add_argument("--verify", type=Path, metavar="PLAN")
    args = parser.parse_args(argv)
    if args.example_calendar:
        if args.calendar or args.coverage or args.verify:
            parser.error("--example-calendar cannot accompany calendar, coverage, or verification")
        print(canonical(synthetic_calendar()))
        return
    if args.calendar is None:
        parser.error("Supply a calendar or --example-calendar")
    try:
        if len(args.coverage or ()) > MAX_COVERAGE_SHARDS:
            raise ValueError("Coverage shard count outside bounds")
        total = 0
        shards = []
        for path in args.coverage or ():
            raw = bounded_read(path)
            total += len(raw)
            if not 0 < len(raw) <= MAX_BYTES or total > MAX_COVERAGE_TOTAL:
                raise ValueError("Coverage shard or aggregate byte limit exceeded")
            shards.append(raw)
        out = build(bounded_read(args.calendar), shards or None)
        if args.verify and canonical(out).encode() != remove_record_terminator(bounded_read(args.verify)):
            raise ValueError("Recomputed plan does not match")
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(canonical(out))


if __name__ == "__main__":
    main()
