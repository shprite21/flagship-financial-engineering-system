"""Floating-point mechanics and real CLI guards, without scoring an empirical grid."""
import importlib.util
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest


ENTRY = Path(__file__).resolve().with_name("run.py")
spec = importlib.util.spec_from_file_location("hmm_exact_entry", ENTRY)
study = importlib.util.module_from_spec(spec)
spec.loader.exec_module(study)


def test_frozen_trials_unique_and_primary_not_outcome_selected():
    p = study.protocol()
    ids = [study.trial_key(x) for x in study.settings(p)]
    assert len(set(ids)) == len(ids) == 27
    assert p["grid"]["primary"] == {"ema": 5, "fraction": .025, "confirm": 10}
    assert "ema5-trade250bp-confirm10" in ids
    assert "already seen" in p["status"]


def test_clock_is_prefix_strict_and_does_not_switch_if_confidence_lapses():
    p = np.array([[.65, .3, .05]] * 3 + [[1, 0, 0]] * 5 + [[0, 1, 0]] * 6)
    ema, mask = study.controlled_clock(p, 1, 3)
    assert np.flatnonzero(mask).tolist() == [5, 11]
    for n in range(1, len(p) + 1):
        earlier, previous = study.controlled_clock(p[:n], 1, 3)
        np.testing.assert_array_equal(earlier, ema[:n])
        np.testing.assert_array_equal(previous, mask[:n])


def test_whole_share_band_is_decision_close_and_trade_must_exceed_threshold():
    from qresearch.equity_account import AccountConfig, simulate_account

    target = np.array([.02, 0., 0.])[:, None, None]
    prices = np.array([[100.], [300.], [300.]])
    kwargs = (prices, ["a","b","c"], target, ["s"], ["t"],
              AccountConfig(initial_cash=10000, commission_bps=0, slippage_bps=0))
    kept = simulate_account(*kwargs, minimum_trade_fraction=.019999)
    blocked = simulate_account(*kwargs, minimum_trade_fraction=.02)
    assert kept["trades"][0]["signal_date"] == "a" and kept["trades"][0]["date"] == "b"
    assert kept["trades"][0]["quantity"] == 2
    assert blocked["trades"] == []
    with pytest.raises(ValueError):
        simulate_account(*kwargs, minimum_trade_fraction=float("nan"))
    assert simulate_account(*kwargs) == simulate_account(*kwargs, minimum_trade_fraction=0.)


def test_seeded_placebos_validate_normalize_map_and_keep_prefix():
    fit = {
        "transition": [[.9,.05,.05],[.05,.9,.05],[.05,.05,.9]],
        "start_probabilities": [.5,.3,.2], "means": [[-2],[0],[2]],
        "covariances": [[[1]], [[1]], [[1]]],
        "state_labels": {"0":"range","1":"high_volatility","2":"trend"},
    }
    a, counts = study.modeled_placebo([fit], [0] * 17, 19)
    b, _ = study.modeled_placebo([fit], [0] * 24, 19)
    c, _ = study.modeled_placebo([fit], [0] * 17, 20)
    np.testing.assert_allclose(a.sum(axis=1), 1.)
    np.testing.assert_array_equal(a, b[:17])
    assert not np.array_equal(a, c) and sum(counts.values()) == 17


def test_real_cli_inspect_and_unpublished_score_stops_before_inputs(tmp_path):
    def run(*args):
        return subprocess.run([sys.executable, str(ENTRY), *map(str,args)], check=False,
                              text=True, capture_output=True, timeout=20)
    seen = run("inspect")
    assert seen.returncode == 0 and "protocol only; not scored" in seen.stdout
    freeze = tmp_path / "freeze.json"
    first = run("freeze", "--output", freeze)
    assert first.returncode == 0 and "Unscored freeze" in first.stdout
    assert run("freeze", "--output", freeze).returncode != 0
    output = tmp_path / "out.json"
    rejected = run("score", "--snapshot", tmp_path / "missing-source.csv",
                   "--manifest", tmp_path / "missing-manifest.json", "--freeze", freeze,
                   "--publication-receipt", tmp_path / "missing-publication.json", "--output", output)
    assert rejected.returncode != 0 and "missing-publication.json" in rejected.stderr
    assert not output.exists()


def test_private_input_wrong_bytes_are_rejected(tmp_path):
    false_panel, false_manifest = tmp_path / "adj_close.csv", tmp_path / "manifest.json"
    false_panel.write_text("date,KO\n", encoding="utf-8")
    false_manifest.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="Byte fingerprint failed"):
        study.check_private_inputs(false_panel, false_manifest, study.protocol())


def test_publication_object_must_contain_each_frozen_source(tmp_path, monkeypatch):
    from hashlib import sha256
    from types import SimpleNamespace

    p = tmp_path / "freeze.json"
    p.write_bytes(study.canonical(study.local_freeze()))
    att = tmp_path / "att.json"
    commit = "a" * 40
    att.write_bytes(study.canonical({
        "schema": "fes-hmm-exact-publication-attestation-v1", "commit": commit,
        "published_at_utc": "2026-01-01T00:00:00Z", "freeze_sha256": sha256(p.read_bytes()).hexdigest(),
        "publication_url": "https://github.com/shprite21/flagship-financial-engineering-system/blob/"
        + commit + "/" + study.FREEZE_LOCATION,
    }))
    fixture = {k: (study.ROOT / k).read_bytes() for k in study.FREEZE_INPUTS}
    fixture[study.FREEZE_LOCATION] = p.read_bytes()

    def cat(args, **_):
        assert args[:3] == ["git","--no-replace-objects","show"]
        return SimpleNamespace(stdout=fixture[args[3].split(":", 1)[1]])

    monkeypatch.setattr(study.subprocess, "run", cat)
    assert study.check_frozen(p, att)["commit"] == commit
    fixture[study.FREEZE_INPUTS[0]] += b"changed"
    with pytest.raises(ValueError, match="published source differs"):
        study.check_frozen(p, att)


def test_partial_signed_move_uses_full_band_and_scheduled_liquidation_is_not_partial():
    from qresearch.equity_account import AccountConfig, simulate_account

    # Gross desired order is 6%, so a 5% gate passes even though the first
    # partial order is only 2%; both signs truncate 1.5 shares toward zero.
    target = np.array([[[.03,-.03]]] * 4)
    price = np.full((4,2), 100.)
    kwargs = (price, ["a","b","c","d"], target, ["s"], ["long", "short"],
              AccountConfig(initial_cash=10000, commission_bps=0, slippage_bps=0, annual_borrow_rate=0))
    account = simulate_account(*kwargs, minimum_trade_fraction=.05, target_trade_fraction=.5, liquidate=True)
    trade_summary = [(t["signal_date"], t["date"], t["quantity"]) for t in account["trades"]]
    assert trade_summary == [("a","b",1), ("a","b",-1), ("c","d",-1), ("c","d",1)]
    with pytest.raises(ValueError):
        simulate_account(*kwargs, target_trade_fraction=0.)
