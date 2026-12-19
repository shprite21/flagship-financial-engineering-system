"""Reconstruct a local NIFTY Bhavcopy daily-mark comparison, never an execution backtest."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import plan
from plan import canonical, digest, hash_id, parse_calendar, remove_record_terminator, stamp, time_text
from data import nse_fo_daily

RULES = {
    "id": "nifty-fo-daily-marks-v1",
    "venue": "XNSE",
    "arms": ["prior_close_direction", "same_atm_call", "same_atm_put", "always_abstain"],
    "origin_stride_sessions": 2,
    "history": "two preceding scheduled sessions, received by the origin open",
    "contract": "earliest reported actual expiry strictly after exit; paired nearest strike, ties lower",
    "marks": "origin-date official close and following scheduled session official close",
    "size": "one dated lot; exact contract identity must match three daily reports",
    "assumed_cost_bps_per_mark": {"base": 10, "stress": 30},
}
CHECKOUT = Path(__file__).resolve().parents[3]
MAX_SESSIONS = 128
MAX_TOTAL_ROWS = 250_000
ARMS = RULES["arms"]
SCENARIOS = RULES["assumed_cost_bps_per_mark"]


def _source(archive):
    return {"session": archive.session.isoformat(), "archive_sha256": archive.archive,
            "receipt_sha256": archive.receipt, "received_utc": time_text(archive.received)}


def _local(path):
    return not str(path).startswith(("//", "\\\\")) and not path.is_symlink()


def _private_external(path):
    if path.resolve().is_relative_to(CHECKOUT):
        raise ValueError("Private input and proof files must stay outside the checkout")


def _read(path, cap):
    if not _local(path) or not path.is_file():
        raise ValueError("Expected a bounded local input file")
    with path.open("rb") as stream:
        body = stream.read(cap + 1)
    if not body or len(body) > cap:
        raise ValueError("Local input size outside bounds")
    return body


def load_archives(directory, sessions, as_of, classification, rights=None, approved_rights_id=None):
    """Reparse original report bytes; normalized JSON alone does not establish provenance."""
    private = classification == "private-retrospective"
    if private and (rights is None or approved_rights_id is None):
        raise ValueError("Private archives require a local rights record and its reviewed digest")
    if private:
        hash_id(approved_rights_id)
        _private_external(rights)
        _private_external(directory)
    if not private and (rights is not None or approved_rights_id is not None):
        raise ValueError("Fixture mode cannot use any private rights record")
    if not _local(directory) or not directory.is_dir():
        raise ValueError("Expected a directory of local Bhavcopy reports")
    result = {}
    total_rows = 0
    for session in sessions:
        day = session["session"]
        receipt_file = directory / f"{day}.receipt.json"
        candidates = [directory / f"{day}.{extension}" for extension in ("csv", "zip")]
        if not receipt_file.exists():
            if any(path.exists() for path in candidates):
                raise ValueError("Local report has no matching receipt")
            continue
        receipt = nse_fo_daily.load_receipt(receipt_file)
        if receipt.classification != classification or receipt.session.isoformat() != day:
            raise ValueError("Local receipt has a different session or scope")
        if receipt.received <= session["end"] or (receipt.publication is not None and
                receipt.publication < session["end"]):
            raise ValueError("Daily report receipt must follow scheduled close, without early publication")
        if receipt.received > as_of:
            # This historical source was not yet present at the evaluation cutoff.
            continue
        archive_file = directory / f"{day}.{receipt.file_kind}"
        if not archive_file.is_file() or sum(path.exists() for path in candidates) != 1:
            raise ValueError("Local report and receipt do not name exactly one input file")
        if private:
            result[day] = nse_fo_daily.inspect_archive(
                archive_file, receipt, rights, approved_rights_id=approved_rights_id, as_of=as_of)
        else:
            result[day] = nse_fo_daily.inspect_archive(archive_file, receipt)
        if "retrospective-backtest" not in result[day].allowed_purposes:
            raise ValueError("Written scope does not cover a private retrospective mark comparison")
        total_rows += len(result[day].rows)
        if total_rows > MAX_TOTAL_ROWS:
            raise ValueError("Cumulative daily audit row count exceeds its bound")
    return result


def _inputs(sessions, reports, classification, as_of):
    by_day = {s["session"]: s for s in sessions}
    if set(reports) - by_day.keys():
        raise ValueError("Unexpected daily archive outside scheduled dates")
    for day, item in reports.items():
        if (day != item.session.isoformat() or item.classification != classification
                or not by_day[day]["end"] < item.received <= as_of):
            raise ValueError("Unexpected daily archive scope or receipt clock")


def _spot(archive):
    spots = {row.underlying_paise for row in archive.rows}
    if len(spots) != 1:
        raise ValueError("Inconsistent reported underlying mark")
    return next(iter(spots))


def _contract(archive, exit_day, spot):
    choices = {}
    for row in archive.rows:
        if row.kind == "IDO" and row.expiry > exit_day:
            terms = (row.expiry, row.listed_expiry, row.strike_paise)
            sides = choices.setdefault(terms, {})
            if row.side in sides:
                raise ValueError("Ambiguous option in daily decision universe")
            sides[row.side] = row
    paired = [key for key, sides in choices.items() if len(sides) == 2 and sides["CE"].lot == sides["PE"].lot]
    if not paired:
        return None
    key = min(paired, key=lambda x: (x[0], abs(x[2] - spot), x[2], x[1]))
    return choices[key]


def _freeze(sessions, archives, index):
    earlier, recent, entry, exit = sessions[index - 2:index + 2]
    history = [archives.get(s["session"]) for s in (earlier, recent)]
    visible = [r for r in history if r is not None and r.received <= entry["start"]]
    signal = {"status": "blocked", "reason": "required_report_not_received_by_origin",
              "inputs": [_source(r) for r in visible], "contracts": None, "side": None}
    if len(visible) == 2:
        first, previous = (_spot(r) for r in visible)
        pair = _contract(visible[-1], date.fromisoformat(exit["session"]), previous)
        if pair is None:
            signal["reason"] = "no_paired_contract_strictly_after_exit"
        else:
            signal.update(status="frozen", reason=None,
                          side=("CE" if first < previous else "PE" if first > previous else "ABSTAIN"),
                          contracts={side: {"contract_id": row.contract_id, "decision_version": row.instrument_version,
                                            "lot": row.lot} for side, row in sorted(pair.items())})
    body = {"policy": digest(RULES), "origin_open_utc": time_text(entry["start"]),
            "entry_session": entry["session"], "entry_close_utc": time_text(entry["end"]),
            "exit_session": exit["session"], "exit_close_utc": time_text(exit["end"]), **signal}
    return {"issue_id": digest(body), **body}


def _score_side(selected, entry, exit):
    if entry is None or exit is None:
        return {"status": "unpriced", "reason": "valuation_report_missing", "values_inr": None}
    contract = selected["contract_id"]
    marked = [next((row for row in archive.rows if row.contract_id == contract), None)
              for archive in (entry, exit)]
    if any(row is None or row.lot != selected["lot"] for row in marked):
        return {"status": "unpriced", "reason": "exact_dated_contract_or_lot_missing", "values_inr": None}
    if any(row.volume <= 0 or row.close_paise is None or row.close_paise <= 0 for row in marked):
        return {"status": "unpriced", "reason": "no_positive_traded_close_mark", "values_inr": None}
    opening, closing = (r.close_paise for r in marked)
    lot = selected["lot"]
    # Convert integer millionths of rupee to Decimal. Arbitrary illustrative fees, not dated venue charges.
    values = {scenario: Decimal(lot * (10_000 * (closing - opening) - rate * (closing + opening)))
              / Decimal(1_000_000) for scenario, rate in SCENARIOS.items()}
    return {"status": "priced", "reason": None, "values_inr": values}


def _review(issue, archives):
    cash = {"status": "abstained", "reason": None, "values_inr": dict.fromkeys(SCENARIOS, Decimal(0))}
    arms = {"always_abstain": cash}
    if issue["status"] == "blocked":
        for arm in ARMS[:-1]:
            arms[arm] = {"status": "blocked", "reason": issue["reason"], "values_inr": None}
        return arms
    entry, exit = (archives.get(issue[name]) for name in ("entry_session", "exit_session"))
    for side, arm in (("CE", "same_atm_call"), ("PE", "same_atm_put")):
        arms[arm] = _score_side(issue["contracts"][side], entry, exit)
    arms["prior_close_direction"] = {"CE": arms["same_atm_call"], "PE": arms["same_atm_put"],
                                      "ABSTAIN": cash}[issue["side"]]
    return arms


def _totals(reviews):
    if not reviews:
        return None
    totals = {arm: {scenario: sum((review[arm]["values_inr"][scenario] for review in reviews), Decimal(0))
                    for scenario in SCENARIOS} for arm in ARMS}
    candidate = totals["prior_close_direction"]
    return {"per_arm_inr": {arm: {s: format(value, ".6f") for s, value in scenarios.items()}
                            for arm, scenarios in totals.items()},
            "candidate_minus_controls_inr": {arm: {s: format(candidate[s] - totals[arm][s], ".6f")
                                                     for s in SCENARIOS} for arm in ARMS[1:]}}


def build(calendar_raw, archive_dir, audit_cutoff, rights=None, approved_rights_id=None):
    manifest, registered_at, sessions = parse_calendar(calendar_raw, RULES)
    if len(sessions) > MAX_SESSIONS:
        raise ValueError("Daily comparator accepts at most 128 scheduled sessions")
    if registered_at > audit_cutoff or sessions[-1]["end"] > audit_cutoff:
        raise ValueError("Comparison calendar must end by the declared audit cutoff")
    classification = ("synthetic-fixture" if manifest["classification"] == "synthetic-fixture"
                      else "private-retrospective")
    archives = load_archives(archive_dir, sessions, audit_cutoff, classification, rights, approved_rights_id)
    _inputs(sessions, archives, classification, audit_cutoff)
    issues = [_freeze(sessions, archives, i) for i in range(2, len(sessions) - 1, RULES["origin_stride_sessions"])]
    # Freeze every origin from its own receipt prefix before accessing valuation marks for any origin.
    reviews = [_review(issue, archives) for issue in issues]
    common = [r for r in reviews if all(arm["values_inr"] is not None for arm in r.values())]
    body = {
        "classification": classification, "purpose": "local-retrospective-daily-mark-mechanics",
        "rules": RULES, "calendar_manifest_sha256": digest(calendar_raw),
        "audit_cutoff_utc": time_text(audit_cutoff), "source_records": [_source(a) for a in archives.values()],
        "operator_rights_pin_sha256": approved_rights_id,
        "source_code_sha256": digest(Path(__file__).read_bytes()),
        "admission_code_sha256": nse_fo_daily.INSTALLED,
        "calendar_parser_sha256": digest(Path(plan.__file__).read_bytes()),
        "scheduled_origins": len(issues), "fully_paired_origins": len(common),
        "arm_status_counts": {arm: dict(sorted(Counter(r[arm]["status"] for r in reviews).items())) for arm in ARMS},
        "origins": [{"issue": issue, "status": {arm: {"status": v["status"], "reason": v["reason"]}
                                                for arm, v in review.items()}}
                    for issue, review in zip(issues, reviews, strict=True)],
        "entire_calendar_paired_totals": _totals(common) if len(common) == len(issues) else None,
        "common_available_descriptive_totals": _totals(common),
        "coverage_selection_possible": len(common) < len(issues),
        "out_of_sample": False, "actual_fills": False, "tradable_returns": False,
        "intraday_eligibility": False, "execution_eligible": False, "signal": "NO SIGNAL",
        "disposition": "INSUFFICIENT_FOR_SIGNAL_OR_EXECUTION_PROMOTION",
    }
    return {"id": digest(body), "body": body}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("calendar", type=Path)
    parser.add_argument("archive_dir", type=Path, help="Local calendar-date-named original reports and receipts")
    parser.add_argument("--audit-cutoff", required=True, type=stamp)
    parser.add_argument("--rights", type=Path, help="Previously reviewed, local rights file for private data")
    parser.add_argument("--approved-rights-id", help="SHA-256 of the reviewed rights record")
    destinations = parser.add_mutually_exclusive_group()
    destinations.add_argument("--verify", type=Path, help="Compare with a previously exported canonical proof")
    destinations.add_argument("--private-output", type=Path, help="Create a new private local proof without printing it")
    args = parser.parse_args()
    try:
        raw = _read(args.calendar, 1_000_000)
        private = plan.read_object(raw).get("classification") == "operator-declared-calendar"
        if private:
            if args.verify is None and args.private_output is None:
                raise ValueError("Private proofs require a new private local output or verification file")
            _private_external(args.calendar)
            _private_external(args.verify or args.private_output)
        if args.private_output is not None and not _local(args.private_output):
            raise ValueError("Expected a new private local output")
        result = build(raw, args.archive_dir, args.audit_cutoff, args.rights, args.approved_rights_id)
        encoded = canonical(result).encode()
        if args.verify is not None:
            if remove_record_terminator(_read(args.verify, 16_000_000)) != encoded:
                raise ValueError("Daily audit proof differs from its declared inputs")
            print(result["id"])
        elif args.private_output is not None:
            with args.private_output.open("xb") as stream:
                stream.write(encoded)
            print(result["id"])
        else:
            print(encoded.decode())
    except OSError:
        parser.error("Unable to read or create the requested local file")
    except (ValueError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
