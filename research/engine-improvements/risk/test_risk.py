"""Safety and statistical invariants for the registered risk evidence."""
import sys
from pathlib import Path
import unittest

import numpy as np
from scipy.stats import norm

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import (
    ASSETS, CONFIDENCE, DRAWS, NAV, P, SEED, WARM, WINDOW, causal_scale,
    circular_index, forecast, parse_panel, score_terms,
)


class RiskStudyTests(unittest.TestCase):
    def test_only_first_daily_value_weighted_table(self):
        header = "Average Value Weighted Returns -- Daily\n," + ",".join(ASSETS) + "\n"
        panel = header + "20171229,1,2,3,4,5\n20180102,1,2,3,4,5\n\n"
        panel += "Average Equal Weighted Returns -- Daily\n,Ignore\n20180102,100\n"
        d, r = parse_panel(panel)
        assert list(d) == ["2018-01-02"]
        np.testing.assert_array_equal(r, [[.01, .02, .03, .04, .05]])
        for bad in ("20180102,-99.99,2,3,4,5", "20180102,1,nan,3,4,5",
                    "20180102,1,2,3,4", "20180102,1,2,3,4,5\n20180102,1,2,3,4,5"):
            with self.assertRaises(ValueError):
                parse_panel(header + bad)

    def test_current_return_cannot_change_current_forecast(self):
        rng = np.random.default_rng(773)
        values = rng.normal(0, .017, size=(WARM + WINDOW + 4, len(ASSETS)))
        j = WARM + WINDOW
        dates = np.array([j, j + 1])
        before, observed = forecast(values, dates)
        edited = values.copy()
        edited[j] -= .09
        after, changed = forecast(edited, dates)
        np.testing.assert_array_equal(before[0], after[0])
        self.assertNotEqual(observed[0], changed[0])
        self.assertTrue(np.allclose(observed[1], changed[1]))
        self.assertFalse(np.allclose(before[1], after[1]))

    def test_causal_scale_warmup_and_update_by_hand(self):
        logs = np.full((WARM + 2, len(ASSETS)), .01)
        logs[WARM] = .02
        sigma = causal_scale(logs, .94)
        self.assertTrue(np.isnan(sigma[:WARM]).all())
        np.testing.assert_allclose(sigma[WARM], .01)
        np.testing.assert_allclose(sigma[WARM + 1], np.sqrt(.94 * .01**2 + .06 * .02**2))

    def test_one_day_control_agrees_with_integrated_risk_simulation(self):
        import pandas as pd
        from qresearch.risk_simulation import RiskConfig, simulate_risk

        rng = np.random.default_rng(1972)
        matrix = rng.normal(0, .02, size=(WARM + WINDOW + 1, len(ASSETS)))
        t = WARM + WINDOW
        forecasts, _ = forecast(matrix, [t])
        prior = matrix[t-WINDOW:t]
        terminal_vector = np.r_[np.ones((1, len(ASSETS))), np.cumprod(1 + prior, axis=0)]
        frame = pd.DataFrame(terminal_vector * 100, columns=ASSETS)
        frame["date"] = pd.bdate_range("2020-01-01", periods=len(frame)).strftime("%Y-%m-%d")
        cfg = RiskConfig(paths=DRAWS, initial_value=NAV, horizon=1, confidence=CONFIDENCE, seed=SEED)
        baseline = simulate_risk(cfg, {"assets": ASSETS, "synthetic": True, "currency": "USD"}, frame)
        metrics = baseline["results"]["Baseline"]["metrics"]
        np.testing.assert_allclose(
            forecasts[0, 0] * NAV, [metrics["var_loss"], metrics["expected_shortfall_loss"]], atol=1e-8, rtol=0,
        )

    def test_fz0_and_identification_at_known_normal_tail(self):
        n = 100_000
        z = norm.ppf((np.arange(n) + .5) / n)
        q = norm.ppf(1 - P)
        e = norm.pdf(q) / P
        score, v, residual = score_terms(z, q, e)
        self.assertAlmostEqual(float(v.mean()), 0, places=12)
        self.assertLess(abs(float(residual.mean())), 5e-5)
        for bad_q, bad_es in [(q - .25, e), (q + .2, e), (q, e - .25), (q, e + .25)]:
            worse, _, _ = score_terms(z, bad_q, bad_es)
            self.assertGreater(worse.mean(), score.mean())
        for bad_es in (-1., 0., q - .1, np.nan):
            with self.assertRaises(ValueError):
                score_terms(z, q, bad_es)

    def test_resampling_preserves_within_block_adjacency(self):
        sample = circular_index(27, 5)
        np.testing.assert_array_equal(sample, circular_index(27, 5))
        self.assertTrue(np.all(np.diff(sample[:, :25].reshape(-1, 5), axis=1) % 27 == 1))
        with self.assertRaises(ValueError):
            circular_index(3, 5)


if __name__ == "__main__":
    unittest.main()
