from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import subprocess
import sys

import pytest

from data import nifty_capture_continuity as audit
from evidence.storage import canonical

START = datetime(2026, 12, 17, 5, 0, tzinfo=timezone.utc)


def at(second):
    return START + timedelta(seconds=second)


def link(kind="connect", second=0):
    return audit.Link(kind=kind, recorded_utc=at(second))


def packet(sequence, second, *, exchange=0, body="b", delivery="observed"):
    return audit.Packet(kind="packet", sequence=sequence, recorded_utc=at(second),
                        exchange_utc=at(exchange), payload_sha256=body * 64, delivery=delivery)


def setup(root, events, *, provider="synthetic-v1", first=100, last=102, known=2,
          boundary_sha="d", epoch="EPOCH1"):
    scope = audit.Scope(
        version=1, market="NSE-FO:NIFTY50-OPTIONS",
        classification="synthetic-fixture" if provider == "synthetic-v1" else "prospective-private",
        provider=provider, channel="SIM:OPTIONS", epoch=epoch,
        sequence_mode="contiguous-packet-sequence", normalized_manifest_sha256="a" * 64,
        capture_metadata_sha256="c" * 64,
    )
    genesis = head = audit.scope_id(scope)
    (root / "scope.json").write_text(canonical(scope.model_dump(mode="json")), encoding="utf-8")
    lines = []
    for n, event in enumerate(events, 1):
        row = audit.Entry(ordinal=n, previous=head, event=event)
        lines.append(canonical(row.model_dump(mode="json")))
        head = audit.entry_id(row)
    (root / "receipts.ndjson").write_bytes(("\n".join(lines) + "\n").encode())
    boundary = audit.Boundary(scope_id=genesis, first=first, last=last, known_utc=at(known),
                              evidence_sha256=boundary_sha * 64)
    (root / "boundary.json").write_text(canonical(boundary.model_dump(mode="json")), encoding="utf-8")
    return {"expected_head": head, "expected_witness": audit.witness_id(boundary)}


def test_prefix_cannot_use_a_later_repair_or_even_see_its_presence(tmp_path):
    base = [link(), packet(100, 1), packet(102, 2)]
    initial = setup(tmp_path, base)
    before = audit.audit(tmp_path, cutoff=at(2), **initial)
    assert before["missing_ranges"] == [[101, 101]] and before["first_seen_repairs"] == 0
    after = setup(tmp_path, base + [link("disconnect", 3), link("connect", 4),
                                    packet(101, 5, delivery="repair")])
    assert audit.audit(tmp_path, cutoff=at(2), **after) == before
    repaired = audit.audit(tmp_path, cutoff=at(5), **after)
    assert repaired["coverage"] == "range-covered" and repaired["missing_sequences"] == 0
    assert repaired["first_seen_repairs"] == 1 and repaired["connections"] == 2
    assert repaired["status"] == "blocked"
    assert repaired["blockers"] == ["includes_first_seen_repairs", "out_of_order_arrivals",
                                    "reconnect_observed"]
    assert repaired["signal"] == "NO SIGNAL" and repaired["execution"] == "disabled"


def test_missing_boundary_is_unknown_and_late_witness_cannot_backdate(tmp_path):
    pins = setup(tmp_path, [link(), packet(100, 1), packet(101, 2)], last=101, known=3)
    out = audit.audit(tmp_path, cutoff=at(2), **pins)
    assert out["coverage"] == "unknown" and out["missing_sequences"] is None
    assert out == audit.audit(tmp_path, cutoff=at(2), expected_head=pins["expected_head"])
    assert audit.audit(tmp_path, cutoff=at(3), **pins)["status"] == "fixture-contiguous"


def test_same_exchange_and_receipt_time_can_contain_distinct_sequences(tmp_path):
    pins = setup(tmp_path, [link(), packet(100, 1), packet(101, 1), packet(102, 1)], known=1)
    report = audit.audit(tmp_path, cutoff=at(1), **pins)
    assert report["status"] == "fixture-contiguous"
    assert report["unique_packets"] == 3 and report["exact_duplicates"] == 0


def test_duplicate_cannot_erase_conflict_or_upgrade_a_repair(tmp_path):
    events = [link(), packet(100, 1, delivery="repair"), packet(100, 2), packet(100, 3, body="f"),
              packet(100, 4)]
    pins = setup(tmp_path, events, last=100)
    report = audit.audit(tmp_path, cutoff=at(4), **pins)
    assert report["unique_packets"] == 1 and report["first_seen_repairs"] == 1
    assert report["exact_duplicates"] == 2 and report["conflicts"] == 1
    assert "conflicting_retransmission" in report["blockers"]


def test_witness_requires_scope_agreement_independent_digest_and_known_clock(tmp_path):
    events = [link(), packet(100, 1)]
    pinned = setup(tmp_path, events, last=100)
    replaced = setup(tmp_path, events, last=100, epoch="EPOCH2")
    with pytest.raises(audit.ContinuityError, match="unmatched_or_reused_boundary"):
        audit.audit(tmp_path, cutoff=at(2), expected_head=replaced["expected_head"],
                    expected_witness=pinned["expected_witness"])
    reused = setup(tmp_path, events, last=100, boundary_sha="c")
    with pytest.raises(audit.ContinuityError, match="unmatched_or_reused_boundary"):
        audit.audit(tmp_path, cutoff=at(2), **reused)


def test_integer_ranges_do_not_enumerate_large_windows_or_launder_outside_sequences(tmp_path):
    last = 2**63 - 1
    pins = setup(tmp_path, [link(), packet(0, 1), packet(last, 2)], first=1, last=last)
    result = audit.audit(tmp_path, cutoff=at(2), **pins)
    assert result["outside_witnessed_range"] == 1
    assert result["missing_sequences"] == last - 1
    assert result["missing_ranges"] == [[1, last - 1]]


@pytest.mark.parametrize("events, reason", [
    ([packet(100, 1)], "receipt_without_connection"),
    ([link(), link("connect", 1)], "invalid_connection_transition"),
    ([link(), link("disconnect", 1), packet(100, 2)], "receipt_without_connection"),
    ([link(), packet(100, 2), packet(101, 1)], "archive_order_or_chain"),
])
def test_invalid_lifecycle_or_clock_fails_without_decision(tmp_path, events, reason):
    pins = setup(tmp_path, events)
    with pytest.raises(audit.ContinuityError, match=reason):
        audit.audit(tmp_path, cutoff=at(2), **pins)


def test_hash_pin_rejects_suffix_removal_and_duplicate_json_fields(tmp_path):
    pins = setup(tmp_path, [link(), packet(100, 1)], last=100)
    path = tmp_path / "receipts.ndjson"
    raw = path.read_bytes()
    path.write_bytes(raw.split(b"\n", 1)[0] + b"\n")
    with pytest.raises(audit.ContinuityError, match="archive_head_mismatch"):
        audit.audit(tmp_path, cutoff=at(2), **pins)
    path.write_bytes(raw.replace(b'"ordinal":1', b'"ordinal":1,"ordinal":1'))
    with pytest.raises(audit.ContinuityError, match="bad_archive_entry"):
        audit.audit(tmp_path, cutoff=at(2), **pins)


def test_prospective_shape_never_authorizes_and_fyers_archive_is_not_opened(tmp_path):
    events = [link(), packet(100, 1)]
    other = setup(tmp_path, events, last=100, provider="upstox")
    result = audit.audit(tmp_path, cutoff=at(2), **other)
    assert result["coverage"] == "range-covered" and result["status"] == "blocked"
    assert result["blockers"] == ["prospective_authorization_unverified"]
    fyers = setup(tmp_path, events, last=100, provider="fyers")
    (tmp_path / "receipts.ndjson").unlink()
    assert audit.audit(tmp_path, cutoff=at(2), **fyers)["blockers"] == ["fyers_scope_restriction"]


def test_cli_has_stable_exit_codes_and_does_not_emit_packet_contents(tmp_path):
    pins = setup(tmp_path, [link(), packet(100, 1)], last=100)
    cwd = Path(__file__).resolve().parents[1]
    command = [sys.executable, "-B", "-m", "data.nifty_capture_continuity", str(tmp_path),
               "--archive-head", pins["expected_head"], "--through-utc", at(2).isoformat()]
    complete = subprocess.run(command + ["--boundary-id", pins["expected_witness"]],
                              cwd=cwd, capture_output=True, text=True, timeout=20)
    assert complete.returncode == 0 and json.loads(complete.stdout)["status"] == "fixture-contiguous"
    assert "SIM:OPTIONS" not in complete.stdout and "b" * 64 not in complete.stdout
    unknown = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=20)
    assert unknown.returncode == 3 and json.loads(unknown.stdout)["coverage"] == "unknown"
    failed = subprocess.run(command + ["--boundary-id", "f" * 64],
                            cwd=cwd, capture_output=True, text=True, timeout=20)
    assert failed.returncode == 2 and json.loads(failed.stdout)["status"] == "rejected"
