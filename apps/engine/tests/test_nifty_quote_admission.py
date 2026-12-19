from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import pytest

from data import nifty_quote_admission as audit

CALENDAR = "b" * 64
MASTER = "c" * 64


def bytes_of(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def identity(raw):
    return {"sha256": sha256(raw).hexdigest(), "bytes": len(raw)}


def version(contract):
    return audit.InstrumentVersion.model_validate_json(bytes_of(contract)).version_id()


def package(*, provider="synthetic-v1", receipt=None):
    synthetic = provider == "synthetic-v1"
    calendar = [{
        "session_date": "2026-12-01", "open_utc": "2026-12-01T03:45:00Z",
        "close_utc": "2026-12-01T10:00:00Z", "known_from_utc": "2026-11-12T13:00:00Z",
        "source_sha256": CALENDAR,
    }]
    master = [{
        "instrument_id": "SIM:FIXTURE", "parent": "NIFTY50", "side": "CE", "settlement": "cash",
        "style": "European", "currency": "INR", "strike_paise": 2500000, "tick_paise": 5,
        "lot_units": 50, "cash_multiplier": 3, "expiry_utc": "2026-12-02T10:00:00Z",
        "last_trade_utc": "2026-12-02T10:00:00Z", "valid_from_utc": "2026-11-01T00:00:00Z",
        "valid_until_utc": "2026-12-02T11:00:00Z", "known_from_utc": "2026-11-01T00:00:00Z",
        "known_until_utc": None, "source_sha256": MASTER,
    }]
    manifest = {
        "version": 1, "classification": "synthetic-fixture" if synthetic else "prospective-private",
        "provider": provider, "exchange": "NSE", "segment": "NSE-FO",
        "product": "NIFTY50-OPTIONS", "exchange_clock": "utc-normalized",
        "receipt_clock": receipt or ("synthetic" if synthetic else "observed-client"),
        "source_format_sha256": "a" * 64, "source_calendar_sha256": CALENDAR,
        "source_master_sha256": MASTER, "capture_evidence_sha256": "d" * 64,
        "normalizer_version": "FIXTURE-NORMALIZER-1",
        "event_start_utc": "2026-12-01T05:00:00Z", "event_end_utc": "2026-12-01T05:01:00Z",
        "receipt_cutoff_utc": "2026-12-01T05:01:00Z",
        "rights": {"purpose": "synthetic-test" if synthetic else "private-local-research",
                   "evidence_sha256": "e" * 64, "valid_from_utc": "2026-12-01T00:00:00Z",
                   "valid_until_utc": "2026-12-02T12:00:00Z", "shared_export": False},
    }
    q = dict(
        version_id=version(master[0]), instrument_id=master[0]["instrument_id"],
        session_date="2026-12-01", bid_ticks=1960, ask_ticks=2040, bid_units=50, ask_units=50,
    )
    quotes = [
        dict(q, local_sequence=1, event_utc="2026-12-01T05:00:00Z",
             received_utc="2026-12-01T05:00:00.250000Z"),
        dict(q, local_sequence=2, event_utc="2026-12-01T05:00:59.900000Z",
             received_utc="2026-12-01T05:01:00Z"),
    ]
    return manifest, calendar, master, quotes


def write(root, manifest, calendar, instruments, quotes):
    raws = {"calendar": bytes_of(calendar), "instruments": bytes_of(instruments),
            "quotes": b"".join(bytes_of(row) + b"\n" for row in quotes)}
    for key, raw in raws.items():
        (root / (f"{key}.ndjson" if key == "quotes" else f"{key}.json")).write_bytes(raw)
    manifest = dict(manifest, inputs={key: identity(raw) for key, raw in raws.items()},
                    quote_count=len(quotes))
    (root / "manifest.json").write_bytes(bytes_of(manifest))


def test_read_only_shape_preflight_at_exact_receipt_cutoff(tmp_path):
    write(tmp_path, *package())
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    report = audit.verify(tmp_path)
    assert report["content_verified"] is True and report["permissions_verified"] is False
    assert report["status"] == "fixture-pass"
    assert (report["quote_rows"], report["structurally_eligible_rows"], report["session_count"]) == (2, 2, 1)
    assert report["max_receipt_delay_us"] == 250000
    assert report["market_research"] == "blocked" and report["execution"] == "disabled"
    assert report["signal"] == "NO SIGNAL"
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


@pytest.mark.parametrize("updates, reason", [
    ({"received_utc": "2026-12-01T05:01:00.000001Z"}, "point_in_time_clock_or_exchange_session"),
    ({"event_utc": "2026-12-01T05:01:00Z"}, "point_in_time_clock_or_exchange_session"),
    ({"event_utc": "2026-12-01T05:01:01Z"}, "point_in_time_clock_or_exchange_session"),
    ({"received_utc": "2026-12-01T05:01:00+05:30"}, "invalid_quote_row"),
    ({"version_id": "0" * 64}, "missing_session_or_contract_version"),
    ({"session_date": "2026-12-02"}, "missing_session_or_contract_version"),
    ({"local_sequence": 1}, "local_sequence_or_receipt_clock"),
    ({"local_sequence": 3}, "local_sequence_or_receipt_clock"),
    ({"bid_ticks": 0}, "invalid_quote_row"),
])
def test_quote_rejects_wrong_clocks_contracts_and_units(tmp_path, updates, reason):
    manifest, calendar, master, quotes = package()
    quotes[1].update(updates)
    write(tmp_path, manifest, calendar, master, quotes)
    with pytest.raises(audit.AdmissionError, match=reason):
        audit.verify(tmp_path)


def test_missing_crossed_undersized_and_stale_are_reported(tmp_path):
    manifest, calendar, master, quotes = package()
    quotes[0].update(received_utc="2026-12-01T05:00:03.000001Z", bid_ticks=2100, ask_units=49)
    quotes[1].update(ask_ticks=None)
    write(tmp_path, manifest, calendar, master, quotes)
    report = audit.verify(tmp_path)
    assert report["structurally_eligible_rows"] == 0 and report["status"] == "blocked"
    assert report["quality_blocker_counts"] == {
        "delayed_receipt": 1, "less_than_one_lot_displayed": 1,
        "locked_or_crossed": 1, "missing_book_side": 1,
    }


@pytest.mark.parametrize("calendar_update, master_update, reason", [
    ({}, {"known_from_utc": "2026-12-01T05:00:01Z"}, "inactive_or_unknown_contract_version"),
    ({}, {"known_until_utc": "2026-12-01T05:01:00Z"}, "inactive_or_unknown_contract_version"),
    ({}, {"last_trade_utc": "2026-12-01T05:01:00Z"}, "inactive_or_unknown_contract_version"),
    ({"close_utc": "2026-12-01T05:01:00Z"}, {}, "point_in_time_clock_or_exchange_session"),
    ({"known_from_utc": "2026-12-01T05:00:00Z"}, {}, "invalid_calendar"),
    ({"session_date": "2026-11-30"}, {}, "invalid_calendar"),
    ({"source_sha256": "f" * 64}, {}, "inconsistent_calendar_or_master_identity"),
    ({}, {"source_sha256": "f" * 64}, "inconsistent_calendar_or_master_identity"),
])
def test_calendar_master_and_bitemporal_boundaries(tmp_path, calendar_update, master_update, reason):
    manifest, calendar, master, quotes = package()
    calendar[0].update(calendar_update)
    master[0].update(master_update)
    for q in quotes:
        q["version_id"] = version(master[0])
    write(tmp_path, manifest, calendar, master, quotes)
    with pytest.raises(audit.AdmissionError, match=reason):
        audit.verify(tmp_path)


def test_rejects_overlapping_alias_but_accepts_adjacent_knowledge_revisions(tmp_path):
    manifest, calendar, master, quotes = package()
    original = master[0]
    master.append(dict(original, instrument_id="SIM:ALIAS"))
    write(tmp_path, manifest, calendar, master, quotes)
    with pytest.raises(audit.AdmissionError, match="ambiguous_bitemporal_contract"):
        audit.verify(tmp_path)
    original["known_until_utc"] = "2026-12-01T05:00:30Z"
    master[1]["known_from_utc"] = original["known_until_utc"]
    for q, c in zip(quotes, master):
        q.update(instrument_id=c["instrument_id"], version_id=version(c))
    write(tmp_path, manifest, calendar, master, quotes)
    assert audit.verify(tmp_path)["status"] == "fixture-pass"


def test_checks_bytes_and_rejects_duplicate_fields_even_with_updated_hash(tmp_path):
    write(tmp_path, *package())
    path = tmp_path / "quotes.ndjson"
    data = path.read_bytes().replace(b'"bid_ticks":1960', b'"bid_ticks":1961')
    path.write_bytes(data)
    with pytest.raises(audit.AdmissionError, match="quote_stream_identity_mismatch"):
        audit.verify(tmp_path)
    data = data.replace(b'"bid_ticks":1961', b'"bid_ticks":1961,"bid_ticks":1961')
    path.write_bytes(data)
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["inputs"]["quotes"] = identity(data)
    manifest_path.write_bytes(bytes_of(manifest))
    with pytest.raises(audit.AdmissionError, match="invalid_quote_row"):
        audit.verify(tmp_path)


def test_new_file_redirects_are_not_allowed(tmp_path):
    write(tmp_path, *package())
    path = tmp_path / "calendar.json"
    other = tmp_path / "elsewhere"
    path.rename(other)
    try:
        path.symlink_to(other)
    except OSError:
        pytest.skip("symlink creation unavailable")
    with pytest.raises(audit.AdmissionError, match="expected_fixed_regular_file"):
        audit.verify(tmp_path)


@pytest.mark.parametrize("provider, receipt, extra", [
    ("upstox", "observed-client", []),
    ("nse-order-trade", "exchange-only", ["exchange_archive_not_client_receipts",
                                         "no_observed_client_receipts"]),
    ("other-candidate", "modeled", ["no_observed_client_receipts"]),
])
def test_caller_digests_cannot_authorize_provider(tmp_path, provider, receipt, extra):
    write(tmp_path, *package(provider=provider, receipt=receipt))
    report = audit.verify(tmp_path)
    assert report["status"] == "blocked" and report["content_verified"] is True
    assert not report["permissions_verified"]
    assert report["source_blockers"] == [
        "permissions_not_independently_verified", "no_real_source_admitted", *extra
    ]


def test_fyers_is_blocked_before_quote_read(tmp_path):
    write(tmp_path, *package(provider="fyers"))
    (tmp_path / "quotes.ndjson").unlink()
    report = audit.verify(tmp_path)
    assert report["status"] == "blocked" and not report["content_verified"]
    assert "fyers_scope_restriction" in report["source_blockers"]


@pytest.mark.parametrize("rights", [
    {"shared_export": True},
    {"shared_export": 0},
    {"valid_until_utc": "2026-12-01T05:01:00Z"},
    {"purpose": "synthetic-test"},
    {"credentials": "should not be accepted or reflected"},
])
def test_rejects_rights_scope_or_extra_fields(tmp_path, rights):
    manifest, *parts = package(provider="upstox")
    changed = deepcopy(manifest)
    changed["rights"].update(rights)
    write(tmp_path, changed, *parts)
    with pytest.raises(audit.AdmissionError, match="invalid_manifest"):
        audit.verify(tmp_path)


def test_schema_version_must_be_a_real_integer(tmp_path):
    manifest, *rest = package()
    manifest["version"] = True
    write(tmp_path, manifest, *rest)
    with pytest.raises(audit.AdmissionError, match="invalid_manifest"):
        audit.verify(tmp_path)


def test_local_entrypoint_exit_codes_and_redaction(tmp_path):
    cwd = Path(__file__).resolve().parents[1]
    cmd = [sys.executable, "-B", "-m", "data.nifty_quote_admission", str(tmp_path)]
    for provider, code in (("synthetic-v1", 0), ("upstox", 3)):
        write(tmp_path, *package(provider=provider))
        result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=20)
        assert result.returncode == code, result.stderr
        assert "SIM:FIXTURE" not in result.stdout and "1960" not in result.stdout
    (tmp_path / "manifest.json").write_text('{"api_token":"dont-print-this"}')
    denied = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=20)
    assert denied.returncode == 2 and "dont-print-this" not in denied.stdout + denied.stderr
    assert json.loads(denied.stdout)["reason"] == "invalid_manifest"
