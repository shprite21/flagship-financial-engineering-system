"""Independent synthetic invariants for exact HMM factorial inference."""

from datetime import date, timedelta
import json
from math import sqrt
from pathlib import Path
from statistics import NormalDist
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inference as inf


def _days(count):
    return [(date(2020, 1, 1) + timedelta(days=i)).isoformat() for i in range(count)]


class ExactHMMInferenceTests(unittest.TestCase):
    def test_did_not_sharpe_of_spread_and_all_three_primary_comparators(self):
        n = 200
        t = np.arange(n, dtype=float)
        static = np.sin(t / 6) / 100
        sparse = static * .83 + .0001
        baseline = np.cos(t / 9) / 150 + .0002
        primary = baseline * .91 + .00045
        arms = dict(zip(inf.ARMS, [static, sparse, baseline, primary], strict=True))
        result = inf.factorial_inference(dates=_days(n), arms=arms)
        for effect, target in (
            ("hmm_sparse_vs_static_daily", static),
            ("hmm_sparse_vs_hmm_daily", baseline),
            ("hmm_sparse_vs_static_sparse", sparse),
        ):
            self.assertAlmostEqual(result["effects"][effect]["mean_net_bps_per_session"],
                                   float((primary - target).mean() * 10_000))
        did = result["effects"]["hmm_by_sparse_difference_in_differences"]
        self.assertAlmostEqual(did["mean_net_bps_per_session"], ((primary - baseline) - (sparse - static)).mean() * 10_000)
        s = lambda x: x.mean() / x.std(ddof=1) * sqrt(252)
        self.assertAlmostEqual(did["delta_annual_sharpe"], (s(primary) - s(baseline)) - (s(sparse) - s(static)))
        self.assertNotAlmostEqual(did["delta_annual_sharpe"], s((primary - baseline) - (sparse - static)))
        self.assertEqual(set(did["intervals_by_block_sessions"]), {"10", "20", "40"})
        self.assertEqual(inf.PRIMARY_BLOCK, result["bootstrap"]["primary_block_sessions"])

    def test_shared_block_bootstrap_matches_direct_date_sampling(self):
        n, length = 87, 20
        rng = np.random.default_rng(799)
        matrix = rng.normal(0, .012, (n, 4)).cumsum(axis=0)
        matrix[:, 1:] += matrix[:, :1]
        actual_mean, actual_sr = inf._resampled_moments(matrix, length)
        sizes = [length] * (n // length) + ([n % length] if n % length else [])
        starts = np.random.default_rng(inf.SEED).integers(n, size=(inf.DRAWS, len(sizes)))
        w = np.array([1, -1, -1, 1])
        expected_means, expected_sr = [], []
        for row in starts[:25]:
            ix = np.concatenate([(start + np.arange(size)) % n for start, size in zip(row, sizes, strict=True)])
            draw = matrix[ix]
            expected_means.append(draw.mean(axis=0) @ w)
            expected_sr.append((draw.mean(axis=0) / draw.std(axis=0, ddof=1) * sqrt(252)) @ w)
        np.testing.assert_allclose(actual_mean[:25] @ w, expected_means, atol=1e-13)
        np.testing.assert_allclose(actual_sr[:25] @ w, expected_sr, atol=1e-11)

    def test_constant_paired_effect_and_sparse_or_flat_returns_are_not_passes(self):
        dates = _days(100)
        x = np.cos(np.arange(100) / 8) / 100
        arms = dict(zip(inf.ARMS, [x, x, x, x + .0002], strict=True))
        result = inf.factorial_inference(dates=dates, arms=arms)
        effect = result["effects"]["hmm_sparse_vs_hmm_daily"]
        np.testing.assert_allclose(effect["intervals_by_block_sessions"]["20"]["mean_net_bps_95_pct"], [2, 2])
        self.assertIsNone(effect["intervals_by_block_sessions"]["40"]["mean_net_bps_95_pct"])
        arms["static_daily"] = None
        arms["hmm_daily"] = np.zeros(100)
        output = inf.factorial_inference(dates=dates, arms=arms)
        missing = output["effects"]["hmm_sparse_vs_static_daily"]
        self.assertIsNone(missing["mean_net_bps_per_session"])
        self.assertEqual(missing["withheld_reason"], "missing_factorial_arm")
        defined_mean = output["effects"]["hmm_sparse_vs_hmm_daily"]
        self.assertIsNotNone(defined_mean["mean_net_bps_per_session"])
        self.assertIsNone(defined_mean["delta_annual_sharpe"])
        self.assertIsNotNone(defined_mean["intervals_by_block_sessions"]["20"]["mean_net_bps_95_pct"])
        self.assertIsNone(defined_mean["intervals_by_block_sessions"]["20"]["delta_annual_sharpe_95_pct"])
        self.assertEqual(json.loads(json.dumps(output, allow_nan=False)), output)

    def test_shifted_dated_arm_or_missing_return_fails_instead_of_intersecting_days(self):
        dates = _days(80)
        arms = {arm: np.zeros(80) for arm in inf.ARMS}
        arms["static_daily"] = {"dates": _days(81)[1:], "returns": np.zeros(80)}
        with self.assertRaisesRegex(ValueError, "mismatched"):
            inf.factorial_inference(dates=dates, arms=arms)
        arms["static_daily"] = np.full(80, np.nan)
        with self.assertRaisesRegex(ValueError, "one finite"):
            inf.factorial_inference(dates=dates, arms=arms)
        arms["static_daily"] = np.zeros(79)
        with self.assertRaisesRegex(ValueError, "one finite"):
            inf.factorial_inference(dates=dates, arms=arms)

    def test_complete_grid_dsr_matches_manual_nonannualized_formula_and_primary_is_fixed(self):
        values = np.random.default_rng(73).normal(.0001, .012, size=260)
        ids = [f"grid-{i}" for i in range(27)]
        trial_map = {key: (values + i * .00003, None) for i, key in enumerate(ids)}
        report = inf.grid_dsr(dates=_days(len(values)), trials=trial_map,
                              expected_trial_ids=ids, primary_trial_id=ids[0])
        self.assertEqual(report["primary_trial_id"], "grid-0")  # deliberately not the highest mean
        self.assertEqual(report["registered_trials"], 27)
        self.assertEqual(report["used_trial_count_in_iid_sensitivity"], 27)
        self.assertFalse(report["effective_independent_trial_count_estimated"])
        sharpe = values.mean() / values.std(ddof=1)
        standardized = (values - values.mean()) / values.std(ddof=0)
        raw_third = (standardized**3).mean()
        pearson_fourth = (standardized**4).mean()
        trial_sharpes = np.array([ret.mean() / ret.std(ddof=1) for ret, _ in trial_map.values()])
        n = NormalDist()
        gamma = .5772156649015329
        cutoff = trial_sharpes.std(ddof=1) * ((1 - gamma) * n.inv_cdf(1 - 1 / 27)
                                              + gamma * n.inv_cdf(1 - 1 / (27 * np.e)))
        expected = n.cdf((sharpe - cutoff) * sqrt((len(values)-1)
                                                 / (1 - raw_third * sharpe + (pearson_fourth - 1)*sharpe**2/4)))
        self.assertAlmostEqual(report["benchmark_daily_sharpe"], cutoff)
        self.assertAlmostEqual(report["dsr"], expected)

    def test_all_unscored_and_failed_trials_retained_no_replacement_or_dsr(self):
        dates = _days(100)
        vals = np.sin(np.arange(100) / 5) / 200
        ids = [f"grid-{i}" for i in range(27)]
        trial_map = {key: (vals + i * .00001, None) for i, key in enumerate(ids)}
        trial_map[ids[4]] = (None, "failed_fit")
        trial_map[ids[9]] = (np.zeros(100), None)
        result = inf.grid_dsr(dates=dates, trials=trial_map, expected_trial_ids=ids, primary_trial_id=ids[4])
        self.assertIsNone(result["dsr"])
        self.assertIsNone(result["primary_daily_sharpe"])
        self.assertEqual(result["scored_trials"], 25)
        self.assertEqual(result["registered_trials"], 27)
        self.assertEqual(result["trial_rows"][4], {"id": ids[4], "status": "not_scored", "reason": "failed_fit",
                                                  "daily_sharpe": None})
        self.assertEqual(result["trial_rows"][9]["reason"], "zero_return_variance")
        del trial_map[ids[9]]
        with self.assertRaisesRegex(ValueError, "27 distinct"):
            inf.grid_dsr(dates=dates, trials=trial_map, expected_trial_ids=ids, primary_trial_id=ids[4])
        equal = {key: (vals, None) for key in ids}
        result = inf.grid_dsr(dates=dates, trials=equal, expected_trial_ids=ids, primary_trial_id=ids[4])
        self.assertIsNone(result["dsr"])
        self.assertEqual(result["withheld_reason"], "zero_cross_trial_sharpe_variance")


if __name__ == "__main__":
    unittest.main()
