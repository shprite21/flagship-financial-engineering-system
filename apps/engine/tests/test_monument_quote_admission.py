import json
from datetime import timedelta
from pathlib import Path
import subprocess
import sys

import pytest

from data.fyers_policy import RESTRICTION, require_research_rights
from data.synthetic_chain import SyntheticChain
from evidence.storage import canonical, digest
from monument import quote_admission as audit, snapshots


def packaged(capture):
    body = snapshots.compute(capture).model_dump(mode="json")
    return canonical(dict(id=digest(dict(kind=snapshots.KIND, body=body)), body=body)).encode()


@pytest.mark.parametrize("cycle", ["weekly", "monthly"])
@pytest.mark.parametrize("scenario, reason", [
    ("fresh", None), ("recovered", None), ("crossed", "crossed_book"),
    ("partial", "missing_quote"), ("stale", "stale_quote"),
])
def test_synthetic_fixture_matrix(cycle, scenario, reason):
    report = audit.fixture_report(cycle, scenario)
    assert report["fixture_identity_verified"] and report["market_research"] == "blocked"
    assert report["signal"] == "NO SIGNAL" and report["execution"] == "disabled"
    assert report["quote_study_eligible_legs"] == (41 if reason else 42)
    assert report["whole_fixture_quote_study"] == ("blocked" if reason else "admitted")
    if reason:
        assert report["per_leg_blocker_counts"][reason] == 1
    for clock in (row["clock"] for row in report["legs"] if row["clock"] is not None):
        assert clock["event_age_us"] == clock["receipt_age_us"] + clock["receipt_delay_us"]
        assert clock["receipt_delay_us"] == 40_000
    assert report["reference_event_skew_us"] == 14_000
    assert report["received_legs"] == (41 if scenario == "partial" else 42)


def test_export_agrees_and_rejects_rehashed_relabelled_or_non_fixture_data():
    capture = SyntheticChain().snapshot("weekly", "fresh")
    raw = packaged(capture)
    assert audit.export_report(raw) == audit.fixture_report("weekly", "fresh")
    # Still a well-formed, fully recomputable snapshot, but not the published fixture.
    first = capture.quotes[0]
    changed = first.model_copy(update={"received": first.received + timedelta(microseconds=1)})
    modified = capture.model_copy(update={"quotes": (changed, *capture.quotes[1:])})
    forged = packaged(modified)
    assert snapshots.replay(forged).body.inputs.quotes[0].received == changed.received
    with pytest.raises(ValueError, match="exact built-in"):
        audit.export_report(forged)
    with pytest.raises(ValueError):
        audit.export_report(raw + b"\n")
    with pytest.raises(ValueError):
        audit.export_report(raw.replace(b"synthetic-local-export", b"upstox-private-local"))
    with pytest.raises(ValueError, match="size"):
        audit.export_report(b" " * (audit.MAX_EXPORT_BYTES + 1))


def test_public_docs_are_not_a_rights_grant():
    inventory = audit.source_inventory()
    states = {row["id"]: row["status"] for row in inventory["sources"]}
    assert states == {
        "synthetic-v1": "synthetic-only", "fyers": "restricted", "upstox-chain": "unverified",
        "upstox-expired-candles": "not-quote-history", "nse-final-reports": "coverage-only",
        "nse-historical-order-trade": "unverified",
    }
    assert inventory["market_research"] == "blocked" and inventory["execution"] == "disabled"
    with pytest.raises(ValueError, match="section 11") as denied:
        require_research_rights()
    assert str(denied.value) == RESTRICTION


def test_cli_uses_safe_exit_output(tmp_path):
    cwd = Path(__file__).resolve().parents[1]
    command = [sys.executable, "-B", "-m", "monument.quote_admission"]
    report = subprocess.run([*command, "fixture", "--scenario", "partial"], cwd=cwd,
                            capture_output=True, text=True, timeout=20, check=True)
    assert json.loads(report.stdout)["whole_fixture_quote_study"] == "blocked"
    bad = tmp_path / "unsafe.json"
    bad.write_text('{"provider":"fyers","self_asserted_rights":true}')
    denied = subprocess.run([*command, "snapshot", str(bad)], cwd=cwd,
                            capture_output=True, text=True, timeout=20)
    assert denied.returncode == 2 and not denied.stdout and "admission failed" in denied.stderr
