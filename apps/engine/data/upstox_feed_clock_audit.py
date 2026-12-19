"""Read-only audit of locally decoded Upstox V3 frames; never qualifies execution."""

import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation
import json
import hashlib
from pathlib import Path
import re
import stat

MAX_BYTES = 32 * 1024**2
MAX_LINE = 256 * 1024
MAX_RECORDS = 100_000
MIN_MS = 946684800000  # 2000-01-01 UTC
MAX_MS = 4102444800000  # 2100-01-01 UTC


class Invalid(ValueError):
    pass


def unique(items):
    keys = dict(items)
    if len(keys) != len(items):
        raise Invalid("duplicate_json_field")
    return keys


def reject_constant(_):
    raise Invalid("nonfinite_json_constant")


def bounded_int(value, lo, hi, *, wire=False):
    if wire and type(value) is str and re.fullmatch(r"[0-9]{1,14}", value):
        value = int(value)
    if type(value) is not int or not lo <= value <= hi:
        raise Invalid("invalid_integer_or_clock")
    return value


def top_status(item):
    if not isinstance(item, dict):
        return "missing_full_depth"
    try:
        market = item["fullFeed"]["marketFF"]
        first = market["marketLevel"]["bidAskQuote"][0]
        if not isinstance(market, dict) or not isinstance(first, dict):
            return "missing_full_depth"
        # The documented quote fields are numeric prices and string quantities.
        bid, ask = (first[k] for k in ("bidP", "askP"))
        if any(type(x) not in (int, Decimal) or not 0 < x <= 10**7 for x in (bid, ask)):
            return "invalid_bid_or_ask"
        if bid >= ask:
            return "nonpositive_or_crossed_spread"
        for label in ("bidQ", "askQ"):
            bounded_int(first[label], 1, 10**12, wire=True)
        # ltt remains optional trade metadata; it does not age a book.
        ltpc = market.get("ltpc", {})
        if not isinstance(ltpc, dict):
            return "invalid_trade_metadata"
        if "ltt" in ltpc:
            bounded_int(ltpc["ltt"], MIN_MS, MAX_MS, wire=True)
    except (IndexError, KeyError, TypeError):
        return "missing_full_depth"
    except Invalid:
        return "invalid_depth_or_trade_metadata"
    return None


def inspect(stream, keys, scope):
    if (not 1 <= len(keys) <= 100 or len(set(keys)) != len(keys) or
            any(not re.fullmatch(r"NSE_FO\|[0-9]{1,16}", key) for key in keys)):
        raise Invalid("invalid_selected_keys")
    if scope not in ("synthetic-fixture", "private-upstox"):
        raise Invalid("invalid_local_scope")
    wanted = set(keys)
    expected = None
    market_seen = False
    snapshot_seen = False
    scope_status = None
    expiry_override = False
    item_count = 0
    bytes_seen = 0
    last_received = MIN_MS
    last_wire = None
    epoch = 0
    counts = Counter()
    alarms = Counter()
    max_nonnegative_transport_delta = None
    digest_state = hashlib.sha256()
    while raw := stream.readline(MAX_LINE + 1):
        item_count += 1
        bytes_seen += len(raw)
        if item_count > MAX_RECORDS or len(raw) > MAX_LINE or bytes_seen > MAX_BYTES:
            raise Invalid("audit_limit")
        digest_state.update(raw)
        try:
            frame = json.loads(raw, object_pairs_hook=unique, parse_float=Decimal,
                               parse_constant=reject_constant, parse_int=lambda t: bounded_int(
                                   int(t) if len(t) <= 14 else None, -10**13, 10**13))
            if not isinstance(frame, dict) or set(frame) != {"epoch", "seq", "received_ms", "message"}:
                raise Invalid("invalid_envelope")
            this_epoch = bounded_int(frame["epoch"], 1, MAX_RECORDS)
            seq = bounded_int(frame["seq"], 1, MAX_RECORDS)
            received = bounded_int(frame["received_ms"], MIN_MS, MAX_MS)
            msg = frame["message"]
            if not isinstance(msg, dict) or received < last_received:
                raise Invalid("invalid_receiver_order")
            wire = bounded_int(msg.get("currentTs"), MIN_MS, MAX_MS, wire=True)
        except (UnicodeError, json.JSONDecodeError, InvalidOperation, RecursionError):
            raise Invalid("invalid_envelope") from None
        last_received = received
        if this_epoch != epoch:
            if this_epoch != epoch + 1:
                raise Invalid("nonconsecutive_receiver_epoch")
            if epoch and not snapshot_seen:
                alarms["prior_epoch_snapshot_missing"] += 1
            epoch = this_epoch
            expected, last_wire = 1, None
            market_seen = snapshot_seen = expiry_override = False
            scope_status = None
            counts["epochs"] += 1
        if seq != expected:
            raise Invalid("receiver_sequence_gap_or_duplicate")
        expected += 1
        if last_wire is not None and wire < last_wire:
            alarms["provider_clock_regressed"] += 1
        last_wire = wire
        delta = received - wire
        if delta < 0:
            alarms["receiver_before_provider_tick"] += 1
        else:
            max_nonnegative_transport_delta = max(delta, max_nonnegative_transport_delta or 0)
        kind = msg.get("type")
        if kind == "market_info":
            info = msg.get("marketInfo")
            status = info.get("segmentStatus") if isinstance(info, dict) else None
            if not isinstance(status, dict) or not isinstance(status.get("NSE_FO"), str):
                raise Invalid("missing_segment_status")
            market_seen = True
            scope_status = status["NSE_FO"]
            expiry_override = bool(info.get("expiringIndexStatus"))
            counts["market_info"] += 1
            continue
        if kind not in ("live_feed", "initial_feed") or not market_seen or not isinstance(msg.get("feeds"), dict):
            raise Invalid("feed_before_status_or_unknown_type")
        feeds = msg["feeds"]
        if not snapshot_seen:
            counts["first_snapshot_frames"] += 1
            if not wanted.issubset(feeds):
                alarms["incomplete_first_snapshot"] += 1
            snapshot_seen = True
        else:
            counts["subsequent_feed_frames"] += 1
        if scope_status != "NORMAL_OPEN":
            alarms["nse_fo_not_normal_open"] += 1
        if expiry_override:
            alarms["expiry_specific_status_requires_master"] += 1
        for key in wanted & feeds.keys():
            reason = top_status(feeds[key])
            counts["selected_rows_seen"] += 1
            if reason:
                alarms[reason] += 1
            else:
                counts["two_sided_rows"] += 1
    if not item_count:
        raise Invalid("empty_input")
    if not snapshot_seen:
        alarms["last_epoch_snapshot_missing"] += 1
    return dict(classification="upstox-decoded-frame-transport-audit", input_scope=scope,
                input_sha256=digest_state.hexdigest(), records=item_count, selected_keys=len(keys),
                counts=dict(sorted(counts.items())), warnings=dict(sorted(alarms.items())),
                maximum_nonnegative_receiver_minus_provider_tick_ms=max_nonnegative_transport_delta,
                exchange_book_event_clock_proven=False, source_sequence_proven=False,
                actual_private_account_verified=False, executable=False, signal="NO SIGNAL",
                execution="disabled")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("local_ndjson", type=Path)
    p.add_argument("--scope", choices=("synthetic-fixture", "private-upstox"), required=True)
    p.add_argument("--instrument", action="append", required=True)
    args = p.parse_args()
    try:
        attr = args.local_ndjson.lstat()
        if (not stat.S_ISREG(attr.st_mode) or getattr(attr, "st_file_attributes", 0) & 1024 or
                str(args.local_ndjson).startswith(("//", "\\\\"))):
            raise Invalid("ordinary_local_file_required")
        with args.local_ndjson.open("rb") as stream:
            result = inspect(stream, args.instrument, args.scope)
    except (Invalid, RecursionError) as exc:
        print(json.dumps(dict(error=str(exc), execution="disabled", signal="NO SIGNAL")))
        return 2
    except OSError:
        print(json.dumps(dict(error="local_input_unavailable", execution="disabled", signal="NO SIGNAL")))
        return 2
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 3 if result["warnings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
