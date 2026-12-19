from io import BytesIO
import json
import subprocess
import sys

import pytest

from data.upstox_feed_clock_audit import Invalid, inspect

A, B = "NSE_FO|2111", "NSE_FO|2112"
T = 1767254401000


def envelope(epoch=1, seq=1, event=T, received=None, kind="market_info", expiry=False):
    message = dict(type=kind, currentTs=str(event))
    if kind == "market_info":
        message["marketInfo"] = {"segmentStatus": {"NSE_FO": "NORMAL_OPEN"}}
        if expiry:
            message["marketInfo"]["expiringIndexStatus"] = {"NSE_FO": {"status": "PENDING"}}
    else:
        quote = dict(bidP=12.4, askP=12.6, bidQ="65", askQ="130")
        node = dict(ltpc={"ltt": str(T - 4000)}, marketLevel={"bidAskQuote": [quote]})
        message["feeds"] = {A: {"fullFeed": {"marketFF": node}}}
    return dict(epoch=epoch, seq=seq, received_ms=event + 50 if received is None else received, message=message)


def serialized(*rows):
    return b"".join(json.dumps(x, separators=(",", ":")).encode() + b"\n" for x in rows)


def test_offsets_are_provider_transport_diagnostics_never_exchange_clock():
    raw = serialized(envelope(), envelope(seq=2, event=T + 100, kind="live_feed"),
                     envelope(seq=3, event=T + 200, kind="live_feed"))
    result = inspect(BytesIO(raw), [A], "synthetic-fixture")
    assert result["counts"] == {"epochs": 1, "market_info": 1, "first_snapshot_frames": 1,
                                "selected_rows_seen": 2, "subsequent_feed_frames": 1,
                                "two_sided_rows": 2}
    assert result["maximum_nonnegative_receiver_minus_provider_tick_ms"] == 50
    assert not result["exchange_book_event_clock_proven"] and not result["source_sequence_proven"]
    assert not result["executable"] and result["warnings"] == {}
    assert A not in json.dumps(result) and "12.4" not in json.dumps(result)


def test_reconnect_requires_its_own_status_and_full_snapshot():
    raw = serialized(envelope(),
                     envelope(epoch=2, event=T + 100, expiry=True),
                     envelope(epoch=2, seq=2, event=T + 200, kind="live_feed"))
    result = inspect(BytesIO(raw), [A, B], "private-upstox")
    assert result["warnings"] == {"prior_epoch_snapshot_missing": 1, "incomplete_first_snapshot": 1,
                                  "expiry_specific_status_requires_master": 1}
    assert result["actual_private_account_verified"] is False
    with pytest.raises(Invalid, match="before_status"):
        inspect(BytesIO(serialized(envelope(), envelope(epoch=2, event=T + 50, kind="live_feed"))),
                [A], "private-upstox")


@pytest.mark.parametrize("seq", [1, 3])
def test_sequence_cannot_hide_duplicate_or_gap(seq):
    with pytest.raises(Invalid, match="sequence_gap_or_duplicate"):
        inspect(BytesIO(serialized(envelope(), envelope(seq=seq, event=T + 100, kind="live_feed"))),
                [A], "synthetic-fixture")


def test_crossed_depth_and_clock_regression_are_not_promotions():
    second = envelope(seq=2, event=T + 100, kind="live_feed")
    crossed = second["message"]["feeds"][A]["fullFeed"]["marketFF"]["marketLevel"]["bidAskQuote"][0]
    crossed["askP"] = 11
    late_wire = envelope(seq=3, event=T + 90, received=T + 160, kind="live_feed")
    result = inspect(BytesIO(serialized(envelope(), second, late_wire)), [A], "synthetic-fixture")
    assert result["warnings"] == {"nonpositive_or_crossed_spread": 1, "provider_clock_regressed": 1}
    assert result["counts"]["two_sided_rows"] == 1


def test_cli_status_and_no_sensitive_wire_echo(tmp_path):
    path = tmp_path / "input.ndjson"
    cli = [sys.executable, "-m", "data.upstox_feed_clock_audit", str(path),
           "--scope", "synthetic-fixture", "--instrument", A]
    live = envelope(seq=2, event=T + 100, kind="live_feed")
    path.write_bytes(serialized(envelope(), live))
    ok = subprocess.run(cli, capture_output=True)
    assert ok.returncode == 0 and json.loads(ok.stdout)["execution"] == "disabled"
    path.write_bytes(serialized(envelope()))
    limited = subprocess.run(cli, capture_output=True)
    assert limited.returncode == 3 and json.loads(limited.stdout)["warnings"]["last_epoch_snapshot_missing"]
    path.write_bytes(b'{"private-token":{"x":1,"x":2}}\n')
    bad = subprocess.run(cli, capture_output=True)
    assert bad.returncode == 2 and json.loads(bad.stdout)["error"] == "duplicate_json_field"
    assert b"private-token" not in bad.stdout + bad.stderr
