"""Stat-arb archive arithmetic and fixture mechanics, never market alpha tests."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "research/validation/stat-arb-multiplicity/audit.py"
spec = importlib.util.spec_from_file_location("stat_arb_multiplicity_audit", SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def test_public_archive_exact_unique_families_and_zeros():
    report = audit.audit_archive()
    assert report["thresholds_per_identical_family"] == 3
    assert report["counts"] == dict(tested=360, nominal=23, stable=218, by=0, joint=0, executable=0,
                                    inner_trade_threshold_selected=0, outer_rebalances=0, outer_pnl=0.)
    assert all(r["tested"] == 36 for r in report["folds"])
    assert report["source_price_panel_replayed"] is False


def test_family_completeness_and_independent_small_by_oracle():
    keys = [("x", "a", "b"), ("x", "a", "c"), ("x", "b", "c")]
    # For these ascending p values n*Hn = 5.5 and all rescaled ranks increase.
    rows = [dict(sector=g, assets=[a,b], p_value=p, dependent_fdr_q=q, diagnostics={"stable": True},
                 statistically_eligible=q<=.05, executable_eligible=False)
            for (g,a,b), p,q in zip(keys, [.002,.015,.035], [.011,.04125,.06416666666666666], strict=True)]
    assert audit._fdr(rows, keys) == dict(tested=3, nominal=3, stable=3, by=2, joint=2, executable=0)
    with pytest.raises(ValueError, match="multiplicity family"):
        audit._fdr(rows[:-1], keys)
    rows[0]["dependent_fdr_q"] = .019
    with pytest.raises(ValueError, match="reconciliation"):
        audit._fdr(rows, keys)


def test_known_formation_and_holdout_break_do_not_leak():
    persistent = audit.synthetic("mixed_persistent")
    broken = audit.synthetic("mixed_holdout_break")
    np.testing.assert_array_equal(persistent.iloc[:audit.START].to_numpy(), broken.iloc[:audit.START].to_numpy())
    assert not persistent.iloc[audit.START:].equals(broken.iloc[audit.START:])
    one, two = audit.freeze(persistent), audit.freeze(broken)
    assert one == two and one["counts"]["tested"] == 36
    assert one["counts"]["joint"] >= 1 and one["counts"]["executable"] == 0
    a, b = audit.evaluate(persistent, one), audit.evaluate(broken, two)
    picked = {tuple(item["assets"]) for item in one["selected"]["by_plus_stability"].values()}
    if audit.ALTERNATIVES[1] not in picked:
        assert a["by_plus_stability"] == b["by_plus_stability"]  # A break in an unused pair cannot change this account.
    # Separately perturb a funded candidate to exercise the realized-account boundary regardless of which fixture pair passed.
    funded = sorted(picked)[0][0]
    changed = persistent.copy()
    changed.loc[changed.index[audit.START:], funded] *= 1.30
    assert audit.freeze(changed) == one
    assert audit.evaluate(changed, one)["by_plus_stability"] != a["by_plus_stability"]
    assert a["cash"] == b["cash"]
    assert all(v["net_pnl"] == 0. and v["sharpe"] is None for v in a["cash"].values())


def test_original_nested_fit_freezes_before_test():
    normal = audit.synthetic("mixed_persistent")
    changed = normal.copy()
    changed.loc[changed.index[audit.START:], "G0A"] *= 1.30
    a, b = audit.original_nested(normal), audit.original_nested(changed)
    assert a["calibration_last"] < a["validation_last"] < a["test_first"]
    assert a["traces"] == b["traces"] and a["selected"] == b["selected"] and a["selected"] is not None
    assert sum(a["trial_status"].values()) == 12 and a["trial_status"]["COMPLETE"] >= 1
    assert a["accounts"] != b["accounts"]


def test_cli_regenerates_and_rejects_tampering(tmp_path):
    cmd = [sys.executable, "-B", str(SCRIPT)]
    result = subprocess.run(cmd, check=True, capture_output=True)
    body = json.loads(result.stdout)["body"]
    assert not body["market_edge_validated"] and not body["executable_universe_validated"]
    assert set(body["synthetic"]) == set(audit.CASES)
    export = tmp_path / "report.json"
    export.write_bytes(result.stdout.rstrip(b"\r\n") + b"\r\n")
    verified = subprocess.run(cmd + ["--verify", str(export)], check=True, capture_output=True)
    assert verified.stdout.strip().decode() == json.loads(result.stdout)["id"]
    export.write_bytes(export.read_bytes() + b" ")
    rejected = subprocess.run(cmd + ["--verify", str(export)], capture_output=True)
    assert rejected.returncode == 2 and b"differs from supplied evidence" in rejected.stderr
