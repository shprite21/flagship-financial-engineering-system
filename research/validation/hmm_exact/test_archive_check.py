"""Published aggregate evidence only; no private panel required."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).with_name("archive_check.py")
spec = importlib.util.spec_from_file_location("hmm_archive_checker", SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def test_exact_archive_matched_net_account_reconciliation():
    b = audit.analyze()["body"]
    assert (b["sessions"], b["first"], b["last"]) == (1255, "2021-01-04", "2025-12-31")
    assert (b["draws"], b["block_sessions"], b["seed"]) == (3999, 20, 1729)
    assert tuple(x["sharpe"] for x in b["cells"].values()) == pytest.approx(
        [-.500079267, -.140102786, .515675283, .592239177], abs=1e-8)
    assert [b["cells"][f"fixed_21_sessions_{arm}"]["annual_turnover_x"] for arm in ("hmm", "static")] == pytest.approx(
        [8.059755091, 7.646741095], abs=1e-8)
    assert not any(x["meets_strict_turnover_target"] for x in b["cells"].values())
    for key, snapshot in {
        "raw_daily_hmm_minus_static": (.359976481, -.071665425, .816076084),
        "controlled_21_session_hmm_minus_static": (.076563893, -.457612520, .620157085),
        "hmm_by_cadence_interaction": (-.283412588, -.791816380, .221050677),
    }.items():
        row = b["contrasts"][key]
        assert (row["sharpe_difference"], *row["sharpe_difference_ci95"]) == pytest.approx(snapshot, abs=1e-8)
        assert row["mean_net_bp_per_session_ci95"][0] < 0 < row["mean_net_bp_per_session_ci95"][1]
    assert not (b["fresh_holdout"] or b["market_price_to_account_replayed"] or b["deployment_eligible"])


def test_fails_closed_on_archive_or_calendar_mismatch(tmp_path):
    tampered = tmp_path / "changed.csv"
    tampered.write_bytes(b"changed")
    with pytest.raises(ValueError, match="pin"):
        audit.load(tampered)
    row = dict(specification="original", arm="static", cost_bps="5", date="2021-01-04", net_return="0", turnover="0")
    with pytest.raises(ValueError, match="duplicate"):
        audit.matched_cells([row, row])
    with pytest.raises(ValueError, match="four complete"):
        audit.matched_cells([row])


def test_cli_rebuilds_and_verifies_crlf_artifact(tmp_path):
    cli = [sys.executable, "-B", str(SCRIPT)]
    published = subprocess.run(cli, capture_output=True, check=True).stdout
    expected = json.loads(published)["id"]
    artifact = tmp_path / "report.json"
    artifact.write_bytes(published.rstrip(b"\r\n") + b"\r\n")
    rebuilt = subprocess.run(cli + ["--verify", str(artifact)], capture_output=True, check=True)
    assert rebuilt.stdout.decode().strip() == expected
