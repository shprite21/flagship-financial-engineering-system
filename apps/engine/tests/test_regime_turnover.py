from hashlib import sha256
from zipfile import ZipFile

import numpy as np
import pytest

from qresearch import regime_turnover as study


def test_controls_preserve_prefix_gross_bound_and_spacing():
    raw = np.zeros((18, 3, 2))
    raw[:, 0, 0] = .2
    raw[6:12, 1, 1] = -.45
    raw[12:, 2, 0] = .1
    for control in study.CONTROLS:
        weights, mask = study.control_targets(raw, 2, control)
        future = raw.copy()
        future[10:] *= -1
        a, b = study.control_targets(future, 2, control)
        assert np.array_equal(weights[:10], a[:10]) and np.array_equal(mask[:10], b[:10])
        assert (np.abs(weights).sum(axis=(1, 2)) <= .65 + 1e-12).all()
        assert (np.diff(np.flatnonzero(mask)) >= control.min_interval).all()
    i = next(k for k in study.CONTROLS if k.name == "interval-5")
    weights, mask = study.control_targets(raw, 2, i)
    assert np.flatnonzero(mask).tolist() == [2, 7, 12, 17]
    assert (weights[6] == weights[2]).all() and not mask[6]


def test_band_and_smoothing_are_distinct_deterministic_rules():
    raw = np.array([.04, .06, .061, .12, 0.])[:, None, None]
    a, mask = study.control_targets(raw, 0, study.Control("band", band=.05))
    assert np.flatnonzero(mask).tolist() == [1, 3, 4]
    np.testing.assert_allclose(a[:, 0, 0], [0., .06, .06, .12, 0.])
    b, _ = study.control_targets(raw, 0, study.Control("smooth", smoothing=.25))
    np.testing.assert_allclose(b[:2, 0, 0], [.01, .0225])


def test_paired_circular_bootstrap_recomputes_delta_sharpe():
    rng = np.random.default_rng(401)
    x = rng.normal(.0002, .012, size=(115, 2))
    x[:, 1] += .45 * x[:, 0]
    draws, block, seed = 151, 13, 19
    observed = study.paired_bootstrap(x, block, draws=draws, seed=seed)
    # Independent comparison explicitly expands all date-paired wrapped indices.
    selector = np.random.default_rng(seed).integers(115, size=(draws, 9))
    indices = ((selector[..., None] + np.arange(block)) % 115).reshape(draws, -1)[:, :115]
    y = x[indices]
    sharpes = y.mean(axis=1) / y.std(axis=1, ddof=1) * np.sqrt(252)
    np.testing.assert_allclose(observed["delta_sharpe_95"],
                               np.quantile(sharpes[:, 0] - sharpes[:, 1], [.025, .975]))
    same = study.paired_bootstrap(np.tile(x[:, :1], (1, 2)), block, draws=draws)
    assert same["mean_net_excess_95"] == same["delta_sharpe_95"] == [0., 0.]
    flat = study.paired_bootstrap(np.tile([.0001, .0002], (115, 1)), block, draws=draws)
    assert flat["delta_sharpe"] is None and flat["delta_sharpe_95"] is None


def test_source_parser_pins_exact_zip_and_chooses_value_weighted_block(tmp_path):
    path = tmp_path / "daily.zip"
    block = """CRSP test fixture\r
  Average Value Weighted Returns -- Daily\r
,Cnsmr,Manuf,HiTec,Hlth,Other\r
20190102,1,1,1,1,1\r
20251231,2,2,2,2,2\r
\r
  Average Equal Weighted Returns -- Daily\r
,Cnsmr,Manuf,HiTec,Hlth,Other\r
20190102,10,10,10,10,10\r
20251231,10,10,10,10,10\r
"""
    with ZipFile(path, "w") as z:
        z.writestr(study.SOURCE_NAME, block)
    digest = sha256(path.read_bytes()).hexdigest()
    result = study._parse_french(path, digest)
    assert result["date"].tolist() == ["2019-01-02", "2025-12-31"]
    np.testing.assert_allclose(result["Cnsmr"].tolist(), [101., 103.02])
    with pytest.raises(ValueError, match="declared byte pin"):
        study._parse_french(path, "0" * 64)


def test_synthetic_entry_has_all_arms_and_both_comparators_without_final_data_claims():
    result = study.run(study.synthetic_panel(), synthetic=True)
    assert result["classification"] == "synthetic mechanics"
    assert result["eligibility"] == "exploratory-only"
    assert result["first_execution_eligible_date"] > result["first_decision_date"]
    assert len(result["accounts"]) == 30 and len(result["paired_contrasts"]) == 27
    normal = next(r for r in result["accounts"] if (r["cost_multiple"], r["policy"], r["budget"]) ==
                  (1, "daily", "hmm"))
    assert normal["observations"] == 500 - 252 and normal["trade_cost_paid"] > 0
    assert "raw_returns" not in result and "equity" not in normal
