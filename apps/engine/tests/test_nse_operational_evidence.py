from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from paper import nse_operational_evidence as f

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
STRATEGY = "a" * 64
DATASET = "b" * 64


def receipt(gate, mode, *, second=0, prereqs=(), **kwargs):
    return f.Receipt(
        gate=gate, strategy=STRATEGY, dataset=DATASET, analytical_basis="nse-cash-inr",
        evidence_kind=mode, recorded_utc=NOW + timedelta(seconds=second),
        origin_sha256=f"{gate:064x}", prerequisites=tuple(r.id() for r in prereqs), **kwargs,
    )


def registry(*rows, provider="other-candidate"):
    return f.Registry(version=1, strategy=STRATEGY, dataset=DATASET, rights_provider=provider,
                      receipts=rows)


def test_repository_retained_baseline_is_historical_only():
    report = f.audit()
    assert [x["id"] for x in report["gates"]] == [f"F{i:02}" for i in range(1, 26)]
    assert report["historical_alternative_steps"] == 10 and report["operational_steps_verified"] == 0
    assert [r["id"] for r in report["gates"] if r["historical_alternative"]] == [
        f"F{i:02}" for i in range(3, 13)]
    assert report["historical_context"]["candidate_decision"] == "rejected"
    assert report["historical_context"]["threefold_cost_return"] < 0
    assert report["historical_context"]["extended_archive_sessions"] == 135
    assert report["historical_context"]["offline_modeled_fills"] == 7
    assert all(r["operational"] == "open" for r in report["gates"])


def test_retained_artifacts_do_not_accept_equal_json_with_different_bytes(tmp_path):
    for file, _ in f.HISTORICAL.values():
        suffix = Path("research") / "validation" / file
        path = tmp_path / suffix
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f.ROOT / suffix, path)
    assert f.audit(root=tmp_path) == f.audit()
    altered = tmp_path / "research/validation/nse-momentum/result.json"
    altered.write_bytes(altered.read_bytes() + b" ")
    with pytest.raises(f.EvidenceError, match="retained_artifact_digest_mismatch"):
        f.audit(root=tmp_path)


def test_cutoff_preserves_prefix_and_disallows_future_prerequisite(tmp_path):
    a = receipt(3, "historical-alternative")
    b = receipt(4, "historical-alternative", prereqs=(a,), second=2)
    before = f.audit(registry=registry(a), cutoff=NOW)
    assert before == f.audit(registry=registry(a, b), cutoff=NOW)
    after = f.audit(registry=registry(a, b), cutoff=NOW + timedelta(seconds=2))
    assert after["gates"][3]["local_evidence"]["status"] == "metadata-present-unverified"
    future = receipt(3, "historical-alternative", second=3)
    early = receipt(4, "historical-alternative", prereqs=(future,), second=1)
    with pytest.raises(f.EvidenceError, match="candidate_dependency_identity_or_clock"):
        f.audit(registry=registry(future, early), cutoff=NOW + timedelta(seconds=4))


def test_fixture_never_qualifies_and_fyers_cannot_be_marked_ready():
    a = receipt(3, "synthetic")
    b = receipt(4, "historical-alternative", prereqs=(a,))
    provider = receipt(1, "credentialed-data")
    report = f.audit(registry=registry(provider, a, b, provider="fyers"), cutoff=NOW)
    assert report["gates"][0]["local_evidence"]["status"] == "provider-use-restricted"
    assert report["gates"][2]["local_evidence"]["status"] == "wrong-evidence-class"
    assert report["gates"][3]["local_evidence"]["status"] == "blocked-by-prerequisite"
    assert report["operational_steps_verified"] == 0


def test_rejected_candidate_cannot_supply_frozen_qualification():
    r = receipt(12, "historical-alternative", outcome="rejected-candidate")
    follow = receipt(13, "qualification", prereqs=(r,))
    output = f.audit(registry=registry(r, follow), cutoff=NOW)
    assert output["gates"][11]["local_evidence"]["status"] == "candidate-rejected"
    assert output["gates"][12]["local_evidence"]["status"] == "blocked-by-prerequisite"


def test_foreign_candidate_duplicate_gates_and_reused_origins_are_not_combined():
    one = receipt(3, "historical-alternative")
    foreign = receipt(5, "historical-alternative").model_copy(update={"strategy": "f" * 64})
    with pytest.raises(f.EvidenceError, match="candidate_or_gate_identity_mismatch"):
        f.audit(registry=registry(one, foreign), cutoff=NOW)
    with pytest.raises(f.EvidenceError, match="candidate_or_gate_identity_mismatch"):
        f.audit(registry=registry(one, one), cutoff=NOW)
    reused = receipt(5, "historical-alternative").model_copy(update={"origin_sha256": one.origin_sha256})
    with pytest.raises(f.EvidenceError, match="duplicate_evidence_receipt_or_origin"):
        f.audit(registry=registry(one, reused), cutoff=NOW)


def test_no_order_is_not_a_fill_and_requires_a_distinct_fixture():
    with pytest.raises(ValueError, match="separate triggered fixture"):
        receipt(19, "prospective-paper", outcome="conditional-no-order")
    with pytest.raises(ValueError, match="double as a fill fixture"):
        receipt(19, "prospective-paper", outcome="conditional-no-order",
                triggered_fixture_sha256=f"{19:064x}")
    row = receipt(19, "prospective-paper", outcome="conditional-no-order",
                  triggered_fixture_sha256="d" * 64)
    out = f.audit(registry=registry(row), cutoff=NOW)
    assert out["gates"][18]["local_evidence"]["outcome"] == "conditional-no-order"
    assert out["gates"][18]["local_evidence"]["status"] == "missing-prerequisites"
    assert out["operational_steps_verified"] == 0


def test_even_complete_registry_is_only_metadata_and_never_operational():
    received = {}
    for gate, (_, dependencies, mode, _) in enumerate(f.STEPS, 1):
        extras = ({"outcome": "conditional-no-order", "triggered_fixture_sha256": "f" * 64}
                  if gate == 19 else {})
        received[gate] = receipt(gate, mode, second=gate,
                                 prereqs=tuple(received[g] for g in dependencies), **extras)
    report = f.audit(registry=registry(*received.values()), cutoff=NOW + timedelta(seconds=25))
    assert report["candidate_local_receipt_steps"] == 25
    assert all(r["local_evidence"]["status"] == "metadata-present-unverified" for r in report["gates"])
    assert report["operational_steps_verified"] == 0 and report["live_execution"] == "disabled"


def test_cli_runs_in_own_checkout_and_rejects_sensitive_extras(tmp_path):
    cwd = Path(__file__).resolve().parents[1]
    cmd = [sys.executable, "-B", "-m", "paper.nse_operational_evidence"]
    complete = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=20)
    assert complete.returncode == 0
    assert json.loads(complete.stdout)["gates"][24]["id"] == "F25"
    file = tmp_path / "local.json"
    file.write_text('{"secret_token":"never-reflect-this"}')
    rejected = subprocess.run([*cmd, "--registry", str(file), "--through-utc", NOW.isoformat()],
                              cwd=cwd, capture_output=True, text=True, timeout=20)
    assert rejected.returncode == 2 and "never-reflect-this" not in rejected.stdout + rejected.stderr
