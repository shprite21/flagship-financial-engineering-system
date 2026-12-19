"""Prospective, manual NAV proxy marks. This module has no order or data transport."""
from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
import json
from pathlib import Path
from urllib.parse import urlsplit
import re
import sqlite3

from evidence.storage import Store, canonical, digest

UTC = timezone.utc
IST = timezone(timedelta(hours=5, minutes=30))
CHECKOUT = Path(__file__).resolve().parents[3]
KIND = "monument_forward_nav_freeze_v1"
ACTION = "monument_forward_nav_receipt_v1"
PHASES = ("entry", "terminal")
NAV_PATTERN = re.compile(r"[1-9][0-9]{0,5}\.[0-9]{4}|0\.[0-9]{4}", flags=re.ASCII)
CASH_PATTERN = re.compile(r"(?:0|[1-9][0-9]{0,11})\.[0-9]{2}", flags=re.ASCII)
TEXT_FIELDS = (
    "strategy", "instrument", "source_method", "capture_clock",
    "counterfactual", "estimator", "omissions",
)
STUDY_FIELDS = set(TEXT_FIELDS) | {
    "schema", "classification", "source", "capital_inr", "haircut_per_leg_bps",
    "execution", "windows", "registered_at_utc",
}


def _now() -> datetime:
    return datetime.now(UTC)


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _parse_stamp(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Expected canonical UTC timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or _stamp(parsed) != value:
        raise ValueError("Expected canonical UTC timestamp")
    return parsed


def _window(study: dict, phase: str) -> tuple[datetime, datetime]:
    window = study["windows"][phase]
    return _parse_stamp(window["opens_utc"]), _parse_stamp(window["closes_exclusive_utc"])


def _day(study: dict, phase: str) -> date:
    value = study["windows"][phase]["valuation_date"]
    result = date.fromisoformat(value)
    if result.isoformat() != value:
        raise ValueError("Expected an ISO valuation date")
    return result


def _entry_midnight(study: dict) -> datetime:
    return datetime.combine(_day(study, "entry"), time(0), tzinfo=IST)


def _json(path: Path) -> dict:
    if path.stat().st_size > 64 * 1024:
        raise ValueError("Unexpectedly large registration/checkpoint file")

    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    result = json.loads(path.read_bytes(), object_pairs_hook=unique_pairs)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def _validate_study(study: dict, now: datetime) -> None:
    if not isinstance(study, dict) or set(study) != STUDY_FIELDS:
        raise ValueError("Unexpected study fields")
    if (study["schema"] != "monument-forward-nav-v1"
            or study["classification"] != "private-educational-forward-proxy"
            or study["execution"] != "disabled"):
        raise ValueError("Expected a private non-executing forward NAV study")
    if any(not isinstance(study[k], str) or not 1 <= len(study[k]) <= 512 for k in TEXT_FIELDS):
        raise ValueError("Expected bounded study metadata")
    if not isinstance(study["source"], str) or not 1 <= len(study["source"]) <= 512:
        raise ValueError("Expected a bounded public source URL")
    url = urlsplit(study["source"])
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        raise ValueError("Use a public HTTPS source URL without credentials")
    if not CASH_PATTERN.fullmatch(study["capital_inr"]) or Decimal(study["capital_inr"]) <= 0:
        raise ValueError("Paper capital must be a positive INR decimal with two places")
    bps = study["haircut_per_leg_bps"]
    if type(bps) is not int or not 0 <= bps < 10_000:
        raise ValueError("Expected a per-leg haircut in whole basis points")
    if set(study["windows"]) != set(PHASES):
        raise ValueError("Expected exactly one entry and one terminal window")
    for phase in PHASES:
        if set(study["windows"][phase]) != {"valuation_date", "opens_utc", "closes_exclusive_utc"}:
            raise ValueError("Unexpected observation window fields")
        opened, closed = _window(study, phase)
        if opened.astimezone(IST).date() != _day(study, phase) or not timedelta(0) < closed - opened <= timedelta(days=1):
            raise ValueError("Expected a bounded observation window beginning on its valuation day (IST)")
    if _day(study, "entry") >= _day(study, "terminal") or _window(study, "entry")[1] > _window(study, "terminal")[0]:
        raise ValueError("Entry must precede terminal valuation, with no overlap")
    registered = _parse_stamp(study["registered_at_utc"])
    if registered > now:
        raise ValueError("Preregistration is dated in the future")
    if registered >= _entry_midnight(study):
        raise ValueError("Preregistration is closed: cannot register at or after the entry valuation day")


def _write_freeze(path: Path, spec: dict) -> dict:
    if "registered_at_utc" in spec:
        raise ValueError("Registration time must come from the local clock, not the specification")
    now = _now()
    body = {**spec, "registered_at_utc": _stamp(now)}
    _validate_study(body, now)
    record = {"id": digest({"kind": KIND, "body": body}), "study": body}
    with path.open("x", encoding="utf-8", newline="\n") as target:
        target.write(json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    return record


def _read_freeze(path: Path) -> dict:
    record = _json(path)
    study = record["study"]
    _validate_study(study, _now())
    if record != {"id": digest({"kind": KIND, "body": study}), "study": study}:
        raise ValueError("Preregistration does not match the registered identity")
    return record


def _receipt(study: dict, phase: str, valuation_date: str, nav: str, received: datetime) -> dict:
    start, end = _window(study, phase)
    if valuation_date != _day(study, phase).isoformat():
        raise ValueError("NAV date must be the exact preregistered valuation date")
    if not start <= received < end:
        raise ValueError("Observation window is not open. No historical or late backfill is accepted")
    if not NAV_PATTERN.fullmatch(nav) or Decimal(nav) <= 0:
        raise ValueError("NAV must be a positive published decimal with exactly four places")
    return {
        "phase": phase,
        "valuation_date": valuation_date,
        "nav_inr": nav,
        "source": study["source"],
        "recorded_at_utc": _stamp(received),
        "provenance": "operator-attested current issuer page observation (not source authenticated)",
    }


def _verify_event(kind: str, body: str, created: str, study: dict) -> dict:
    value = json.loads(body)
    if kind != ACTION or value["recorded_at_utc"] != created:
        raise ValueError("Unexpected event type or inconsistent ledger receipt clock")
    received = _parse_stamp(created)
    if received <= _parse_stamp(study["registered_at_utc"]):
        raise ValueError("NAV receipt predates registration")
    reconstructed = _receipt(study, value["phase"], value["valuation_date"], value["nav_inr"], received)
    if body != canonical(reconstructed):
        raise ValueError("Ledger receipt conflicts with the frozen schema or source")
    return value


def _read_events(con: sqlite3.Connection, record: dict) -> dict:
    rows = con.execute(
        "SELECT action,body,created FROM events WHERE artifact=? ORDER BY seq",
        (record["id"],),
    ).fetchall()
    result = {}
    for kind, body, created in rows:
        value = _verify_event(kind, body, created, record["study"])
        if value["phase"] in result or (value["phase"] == "terminal" and "entry" not in result):
            raise ValueError("Duplicated phase or terminal mark without a prior entry mark")
        result[value["phase"]] = value
    return result


def _record(store: Store, record: dict, phase: str, valuation_date: str, nav: str) -> None:
    with store.db() as con:
        # Admission and uniqueness in one write transaction, including the actual ledger receipt clock.
        con.execute("BEGIN IMMEDIATE")
        events = _read_events(con, record)
        value = _receipt(record["study"], phase, valuation_date, nav, _now())
        if phase == "terminal" and "entry" not in events:
            raise ValueError("No prior entry; the study remains cash-only")
        if phase in events:
            if events[phase]["nav_inr"] != nav:
                raise ValueError("Phase already recorded; a later NAV cannot replace the first one")
            return
        con.execute(
            "INSERT INTO events(artifact,action,body,created) VALUES(?,?,?,?)",
            (record["id"], ACTION, canonical(value), value["recorded_at_utc"]),
        )


def _cash_string(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN), "f")


def _summary(record: dict, receipts: dict, now: datetime) -> dict:
    study = record["study"]
    capital = Decimal(study["capital_inr"])
    haircut = Decimal(study["haircut_per_leg_bps"]) / 10_000
    entry = receipts.get("entry")
    terminal = receipts.get("terminal")
    if any(_parse_stamp(value["recorded_at_utc"]) > now for value in receipts.values()):
        raise ValueError("A receipt cannot appear before its recorded time")
    state = "awaiting_entry_receipt"
    if terminal is not None:
        state = "terminal_proxy_mark_complete"
    elif entry is not None:
        state = "proxy_open_awaiting_terminal_receipt" if now < _window(study, "terminal")[1] else "terminal_unpriced"
    elif now >= _window(study, "entry")[1]:
        state = "entry_missed_cash_only"

    marked = stressed = relative = stressed_relative = None
    if terminal is not None:
        with localcontext() as ctx:
            ctx.prec = 40
            gross = capital * Decimal(terminal["nav_inr"]) / Decimal(entry["nav_inr"])
            sensitivity = gross * (1 - haircut) ** 2
            marked, stressed = _cash_string(gross), _cash_string(sensitivity)
            relative, stressed_relative = _cash_string(gross - capital), _cash_string(sensitivity - capital)

    return {
        "freeze_id": record["id"],
        "registered_at_utc": record["study"]["registered_at_utc"],
        "as_of_utc": _stamp(now),
        "state": state,
        "execution": "disabled",
        "actual_orders": 0,
        "actual_fills": 0,
        "cash_baseline_inr": str(capital),
        "unallocated_paper_cash_inr": str(capital) if entry is None else "0.00",
        "entry_proxy_allocation_inr": str(capital) if entry else "0.00",
        "terminal_proxy_value_inr": marked,
        "terminal_haircut_proxy_value_inr": stressed,
        "terminal_proxy_difference_vs_cash_inr": relative,
        "terminal_haircut_proxy_difference_vs_cash_inr": stressed_relative,
        "receipts": list(receipts.values()),
        "next_milestone": (
            record["study"]["windows"]["entry"] if state == "awaiting_entry_receipt" else
            record["study"]["windows"]["terminal"] if state == "proxy_open_awaiting_terminal_receipt" else None
        ),
    }


def _restore_origin(record: dict, target: Path, origin_path: Path) -> Store:
    # No observation can already have been admitted before this cutoff. After it,
    # require the original private SQLite database, since a receipt could have been lost.
    now = _now()
    study = record["study"]
    if now >= _window(study, "entry")[0]:
        raise ValueError("Empty origin cannot be restored once capture opens; use the original ledger")
    origin = _json(origin_path)
    origin_time = _parse_stamp(origin["as_of_utc"])
    if not _parse_stamp(record["study"]["registered_at_utc"]) <= origin_time <= now:
        raise ValueError("Initial status time conflicts with the preregistration")
    if (
        origin_time >= _entry_midnight(study)
        or canonical(origin) != canonical(_summary(record, {}, origin_time))
    ):
        raise ValueError("Initial status is not the exact empty pre-entry checkpoint")
    target.mkdir(parents=True, mode=0o700, exist_ok=False)
    store = Store(target)
    if store.put(KIND, record["study"]) != record["id"]:
        raise ValueError("Restoration failed to preserve the original freeze identity")
    return store


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("freeze", "start", "restore-origin", "status", "capture"):
        command = sub.add_parser(action)
        command.add_argument("--protocol", type=Path, required=True, help="private frozen protocol JSON")
        if action == "freeze":
            command.add_argument("--spec", type=Path, required=True, help="private study specification, without a timestamp")
            continue
        command.add_argument("--store", type=Path, required=True, help="private local evidence store directory")
        if action == "restore-origin":
            command.add_argument("--origin", type=Path, required=True, help="private dated empty status checkpoint")
        if action == "capture":
            command.add_argument("--phase", choices=PHASES, required=True)
            command.add_argument("--valuation-date", required=True, help="issuer date displayed next to NAV")
            command.add_argument("--nav", required=True, help="current four-decimal INR NAV for the registered instrument")
            command.add_argument(
                "--attest-current-issuer-page", action="store_true", required=True,
                help="I am viewing the current public issuer page and confirming date and selected plan now",
            )
    args = parser.parse_args()
    try:
        paths = [getattr(args, key, None) for key in ("protocol", "spec", "store", "origin")]
        if any(path is not None and path.resolve().is_relative_to(CHECKOUT) for path in paths):
            raise ValueError("Keep the protocol, checkpoint and ledger outside the repository")
        if args.action == "freeze":
            _write_freeze(args.protocol, _json(args.spec))
            return
        record = _read_freeze(args.protocol)
        study = record["study"]
        if args.action == "restore-origin":
            store = _restore_origin(record, args.store, args.origin)
        else:
            if args.action != "start" and not (args.store / "registry.sqlite").is_file():
                raise ValueError("No initialized ledger. Start or restore the existing preregistration first")
            if args.action == "start":
                args.store.mkdir(parents=True, mode=0o700, exist_ok=True)
            store = Store(args.store)
            if args.action == "start":
                with store.db() as con:
                    row = con.execute("SELECT created FROM artifacts WHERE id=?", (record["id"],)).fetchone()
                if row is None:
                    if _now() >= _entry_midnight(study):
                        raise ValueError("Ledger was not started before the entry day; use the preserved origin")
                    store.put(KIND, record["study"])
        if store.get(record["id"], KIND) != record["study"]:
            raise ValueError("Ledger is not bound to the frozen registration")
        if args.action == "capture":
            _record(store, record, args.phase, args.valuation_date, args.nav)
        with store.db() as con:
            receipts = _read_events(con, record)
        print(json.dumps(_summary(record, receipts, _now()), ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
        parser.exit(2, f"Paper forward: {exc}\n")


if __name__ == "__main__":
    main()
