import itertools
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coverage_diagnostics import es_backtest, var_backtests
from run import ASSETS, DRAWS, SEED, WARM, WINDOW, forecast, score_terms
from run_diagnostics import T_DF, T_SCALE_SEED, compare_forecasts, student_innovations


def hand_lr(rows):
    def count_loglik(k, n):
        if not (0 < k < n):
            return 0.
        return k * math.log(k / n) + (n - k) * math.log(1 - k / n)
    n = sum(sum(row) for row in rows)
    k = sum(row[1] for row in rows)
    return 2 * (sum(count_loglik(b, a + b) for a, b in rows) - count_loglik(k, n))


class DiagnosticsTests(unittest.TestCase):
    def test_independence_exact_reference_matches_brute_force_binary_placements(self):
        sequence = np.array([0, 0, 0, 1, 1, 1, 0, 0], dtype=bool)
        report = var_backtests(sequence)
        expected = hand_lr(((3, 1), (1, 2)))
        self.assertAlmostEqual(report["christoffersen_independence"]["lr"], expected)
        self.assertEqual(report["transitions"], {"n00": 3, "n01": 1, "n10": 1, "n11": 2})
        above = 0
        for positions in itertools.combinations(range(8), 3):
            seq = [i in positions for i in range(8)]
            counter = [[0, 0], [0, 0]]
            for before, after in zip(seq, seq[1:]):
                counter[before][after] += 1
            above += hand_lr(counter) >= expected - 1e-12
        expected_p = above / math.comb(8, 3)
        self.assertEqual(report["christoffersen_independence"]["p_exact_conditional_order"], expected_p)

    def test_same_marginal_coverage_different_clustering(self):
        adjacent, scattered = np.zeros((2, 200), dtype=bool)
        adjacent[31:41] = True
        scattered[5:200:20] = True
        a, b = var_backtests(adjacent), var_backtests(scattered)
        self.assertAlmostEqual(a["kupiec_unconditional"]["p_exact_binomial_lr"], 1)
        self.assertEqual(a["kupiec_unconditional"], b["kupiec_unconditional"])
        self.assertEqual(a["hit_runs"], 1)
        self.assertEqual(b["hit_runs"], 10)
        self.assertLess(a["christoffersen_independence"]["p_exact_conditional_order"], .01)
        self.assertGreater(b["christoffersen_independence"]["p_exact_conditional_order"], .05)
        self.assertLess(a["christoffersen_conditional_coverage"]["p_mc_conditional_on_first_hit"], .01)
        for row in a, b:
            cc = row["christoffersen_conditional_coverage"]
            self.assertAlmostEqual(cc["lr"], cc["transition_only_coverage_lr"] + row["christoffersen_independence"]["lr"])
        self.assertEqual(a, var_backtests(adjacent))  # deterministic finite reference

    def test_boundary_likelihoods_and_ties(self):
        for fill in [False, True]:
            hits = np.full(60, fill)
            result = var_backtests(hits)
            self.assertIsNone(result["christoffersen_independence"]["lr"])
            self.assertIsNone(result["christoffersen_independence"]["p_exact_conditional_order"])
            expected = -120 * math.log(.05 if fill else .95)
            self.assertAlmostEqual(result["kupiec_unconditional"]["lr"], expected)
            self.assertLess(result["kupiec_unconditional"]["p_exact_binomial_lr"], .05)
        hits = np.zeros(120, dtype=bool)
        hits[5::10] = True
        ties = var_backtests(hits, ties=1)
        self.assertEqual(ties["var_ties"], 1)
        self.assertIsNone(ties["kupiec_unconditional"]["p_exact_binomial_lr"])
        self.assertIsNone(ties["christoffersen_independence"]["p_exact_conditional_order"])
        self.assertIsNone(ties["christoffersen_conditional_coverage"]["p_mc_conditional_on_first_hit"])
        with self.assertRaises(ValueError):
            var_backtests([0, 1])

    def test_es_known_residual_and_directional_block_results(self):
        q, e = .02, .03
        hits = np.zeros(240, dtype=bool)
        hits[[5, 16, 41, 51, 72, 93, 111, 144, 159, 184, 200, 235]] = True
        report = var_backtests(hits)
        # Exactly 5% VaR hits with losses 4% versus a forecast ES of 3%.
        observed = np.where(hits, .04, .0)
        _, _, residual = score_terms(observed, q, e)
        self.assertAlmostEqual(residual.mean(), -.01)
        result = es_backtest(residual, report)
        self.assertAlmostEqual(result["mean_residual_usd"], -1000.)
        self.assertTrue(result["inference_available"])
        self.assertTrue(all(x["p_underestimation_centered"] <= x["p_two_sided_centered"]
                            for x in result["block_results"].values()))
        # A constant coverage-aligned miss has no empirical block variability.
        degenerate = es_backtest(np.full(len(hits), -.01), report)
        self.assertFalse(degenerate["inference_available"])
        self.assertEqual(degenerate["block_results"]["20"]["withheld_reason"], "degenerate_block_means")
        periodic = np.arange(240) % 20 == 5
        _, _, periodic_residual = score_terms(np.where(periodic, .04, .0), q, e)
        periodic_result = es_backtest(periodic_residual, var_backtests(periodic))
        self.assertIn("p_two_sided_centered", periodic_result["block_results"]["5"])
        self.assertEqual(periodic_result["block_results"]["20"]["withheld_reason"], "degenerate_block_means")

    def test_es_withholds_if_hits_sparse_clustered_or_tied(self):
        for indices, ties, reason in (
            ([3, 30, 55], 0, "insufficient_breaches"),
            (list(range(10, 30)), 0, "insufficient_breach_runs"),
            (list(range(5, 200, 15)), 1, "var_ties"),
        ):
            hits = np.zeros(200, dtype=bool)
            hits[indices] = True
            result = es_backtest(np.arange(200) * .0001, var_backtests(hits, ties=ties))
            self.assertFalse(result["inference_available"])
            self.assertEqual(result["withheld_reason"], reason)
            self.assertEqual(result["block_results"], {})

    def test_student_shape_scaling_and_comparator_no_leakage(self):
        sample = student_innovations([[1, 2], [3, 4]], [1, 16])
        np.testing.assert_allclose(sample, [[2, 4], [1.5, 2]])
        with self.assertRaises(ValueError):
            student_innovations([[1, 2]], [0])
        g = np.random.default_rng(SEED).standard_normal((DRAWS * 10, 2))
        chi = np.random.default_rng(T_SCALE_SEED).chisquare(T_DF, len(g))
        t = student_innovations(g, chi)
        np.testing.assert_allclose(np.cov(t, rowvar=False), np.eye(2), atol=.025)
        self.assertGreater((abs(t) > 4).sum(), 10 * (abs(g) > 4).sum())
        j = WARM + WINDOW
        rng = np.random.default_rng(773)
        values = rng.normal(0, .017, size=(j + 4, len(ASSETS)))
        targets = np.array([j, j + 1])
        reference, _ = forecast(values, targets)
        before, actual = compare_forecasts(values, targets)
        np.testing.assert_array_equal(before[:, :-1, :], reference)
        after = values.copy()
        after[j:] *= 10
        updated, changed = compare_forecasts(after, targets)
        np.testing.assert_array_equal(before[0], updated[0])
        self.assertNotAlmostEqual(actual[0], changed[0])
        self.assertGreater(np.max(abs(updated[1, -1] - before[1, -1])), 1e-6)

    def test_cli_bad_archive_cannot_create_a_report(self):
        with TemporaryDirectory() as temp:
            archive = Path(temp) / "other.zip"
            archive.write_bytes(b"substitution refused")
            out = Path(temp) / "risk.json"
            cli = Path(__file__).with_name("run_diagnostics.py")
            proc = subprocess.run([sys.executable, "-B", str(cli), "--panel", str(archive), "--out", str(out)],
                                  capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("exact registered October 2026 archive", proc.stderr)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
