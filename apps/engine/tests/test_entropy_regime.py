"""Independent causal invariants and the registered research action entry point."""
from dataclasses import replace
import json
from math import log
from time import sleep

from fastapi.testclient import TestClient
import numpy as np
from pydantic import ValidationError
import pytest

from qresearch.entropy_regime import (EntropyRegimeConfig, Point, Stoplight, Thresholds,
                                      classify, entropy_regime, normalized_shannon,
                                      state_bin, synthetic_points)


def test_entropy_known_values_and_symmetric_bin_edges():
    assert normalized_shannon((1, 1, 1, 1, 1)) == pytest.approx(1)
    assert normalized_shannon((0, 0, 5, 0, 0)) == 0
    assert normalized_shannon((5, 0, 0, 0, 5)) == pytest.approx(log(2) / log(5))
    for z in (0, .3, .5, .75, 1.5, 1.51, 100):
        assert state_bin(z) == 4 - state_bin(-z)
    with pytest.raises(ValueError):
        normalized_shannon((0, 0, 0, 0, 0))


def test_raw_state_and_thresholds_ignore_the_current_and_future_values_correctly():
    cfg = EntropyRegimeConfig()
    points = synthetic_points(cfg)
    base = classify(points, cfg)
    i = 245
    changed = points[:i] + (replace(points[i], value=.2),) + points[i+1:]
    recomputed = classify(changed, cfg)
    assert base[:i] == classify(points[:i], cfg) == recomputed[:i]
    assert base[i]["state_bin"] != recomputed[i]["state_bin"]
    assert recomputed[i]["state_bin"] == "deep_positive"
    for key in ("normalization_rms", "reference_first", "reference_last",
                "green_enter", "green_exit", "red_exit", "red_enter"):
        assert base[i][key] == recomputed[i][key]
    expected_rms = np.sqrt(np.mean([p.value**2 for p in points[i-cfg.normalization_window:i]]))
    assert base[i]["normalization_rms"] == pytest.approx(expected_rms, abs=1e-15)
    ref = [row["smoothed_entropy"] for row in base[i-cfg.reference_window:i]]
    thresholds = np.quantile(ref, [.25, .40, .60, .75], method="linear")
    assert [base[i][k] for k in ("green_enter", "green_exit", "red_exit", "red_enter")] == pytest.approx(thresholds)
    assert base[i]["reference_count"] == 100
    assert base[i]["reference_last"] == points[i-1].date < points[i].date
    assert base[i]["reference_first"] == points[i-100].date
    assert base[i]["smoothed_entropy"] == pytest.approx(np.mean([row["raw_entropy"] for row in base[i-7:i+1]]))


def test_direction_is_not_inferred_and_default_has_all_three_colors():
    cfg = EntropyRegimeConfig()
    points = synthetic_points(cfg)
    mirrored = tuple(replace(p, value=-p.value if p.value is not None else None) for p in points)
    a, b = classify(points, cfg), classify(mirrored, cfg)
    assert {r["status"] for r in a} == {"warming", "green", "yellow", "red"}
    for aa, bb in zip(a, b):
        for key in ("raw_entropy", "smoothed_entropy", "status", "proposed", "eligibility", "confirmations"):
            assert aa[key] == bb[key]
    assert all(r["eligibility"] != "other_research_checks_required"
               for r in a if r["status"] != "green" or r["proposed"] != "green")


def test_consecutive_confirmation_hysteresis_and_tie():
    bounds = Thresholds(.25, .4, .6, .75)
    light = Stoplight()
    assert bounds.propose(light.status, .20) == "green"
    assert light.step("green", 2) == (1, False)
    assert light.step("red", 2) == (1, False)
    assert light.step("green", 2) == (1, False)
    assert light.step("green", 2) == (2, True)
    assert bounds.propose(light.status, .3) == "green"  # cannot enter, but can hold
    assert bounds.propose(light.status, .41) == "yellow"
    assert light.step("red", 2) == (1, False)
    assert light.status == "green"
    assert light.step("red", 2) == (2, True)
    assert bounds.propose(light.status, .7) == "red"
    assert bounds.propose(light.status, .59) == "yellow"
    assert Thresholds(.6, .6, .6, .6).propose("red", .1) == "yellow"


def test_missing_close_resets_reference_and_degenerate_data_never_turns_green():
    cfg = EntropyRegimeConfig(scenario="missing_close")
    points = synthetic_points(cfg)
    rows = classify(points, cfg)
    gap = cfg.observations // 2
    assert rows[0]["status"] == "warming"  # first close has no prior price
    assert [r["status"] for r in rows[gap:gap+2]] == ["unavailable", "unavailable"]
    assert rows[gap + 2]["status"] == "warming"
    assert rows[gap + 2]["reference_count"] == 0
    first = next(r for r in rows[gap+2:] if r["reference_count"] == cfg.reference_window)
    assert first["reference_first"] > points[gap+1].date
    flat = classify(tuple(Point(p.date, 0.) for p in points), cfg)
    assert {r["status"] for r in flat} == {"warming", "unavailable"}
    assert flat[-1]["reason"] == "degenerate_prior_scale"
    assert all(r["eligibility"] == "unavailable" for r in flat)


def test_cancel_limits_and_no_provider_fields():
    with pytest.raises(ValidationError):
        EntropyRegimeConfig(green_enter_percentile=.70)
    with pytest.raises(ValidationError):
        EntropyRegimeConfig(history_id="not-allowed")
    with pytest.raises(InterruptedError):
        entropy_regime(EntropyRegimeConfig(), cancel=lambda: True)
    with pytest.raises(ValueError, match="unique increasing"):
        classify((Point("2000-01-03", 0.01), Point("2000-01-03", -.01)), EntropyRegimeConfig())


def test_evidence_catalog_job_and_exact_export_replay(tmp_path, monkeypatch):
    import flagship_api as api
    from qresearch.replay import replay

    token = "isolated-entropy-test-token"
    monkeypatch.setenv("Q_ENGINE_TOKEN", token)
    monkeypatch.setattr(api, "ROOT", tmp_path)
    monkeypatch.setattr(api, "_store", None)
    monkeypatch.setattr(api.research_api, "_workspace", None)
    # Test real routes and executor without starting any unrelated background services.
    client = TestClient(api.app, headers={"x-q-engine-token": token})
    try:
        catalog = client.get("/api/evidence/catalog").json()
        defaults = catalog["quant"]["entropy-stoplight"]["defaults"]
        assert defaults["reference_window"] == 100 and defaults["smoothing"] == 8
        assert client.post("/api/evidence/actions/entropy-stoplight",
                           json={"payload": {"scenario": "live"}}).status_code == 422
        response = client.post("/api/evidence/actions/entropy-stoplight", json={"payload": defaults})
        assert response.status_code == 200, response.text
        job = response.json()["id"]
        for _ in range(200):
            event = client.get("/api/evidence/artifacts/job/" + job).json()["events"][-1]
            if event["action"] in {"completed", "failed", "cancelled"}:
                break
            sleep(.01)
        assert event["action"] == "completed", event
        result = event["body"]["artifact_id"]
        export = client.get("/api/evidence/artifacts/quant_result/" + result + "/export")
        assert export.status_code == 200, export.text
        path = tmp_path / "entropy.json"
        path.write_bytes(export.content)
        artifact = json.loads(export.content)
        assert artifact["synthetic"] is True and artifact["execution"] == "disabled"
        assert "entropy_regime.py" in artifact["code"]["source_hashes"]
        assert replay(path)["verified"]
    finally:
        if api.research_api._workspace is not None:
            api.research_api._workspace.executor.shutdown(wait=True, cancel_futures=False)
        client.close()
