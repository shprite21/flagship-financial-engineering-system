"""Chronology, cash conservation, willingness, and evidence regressions."""
from json import loads
import unittest

import study as m
from replay_compat import rebind_runtime


class StudyTests(unittest.TestCase):
    def test_widening_cannot_force_same_customer_fill(self):
        cfg = m.SimulationConfig()
        args = (1.00, 0, .04, .01, 3, .10, cfg, m.Scenario("test"))
        self.assertEqual(m.customer_fill(m.Quote(.96, 1.02, 3, 3, 0), *args), (-3, 1.02))
        self.assertEqual(m.customer_fill(m.Quote(.94, 1.04, 3, 3, 0), *args), (0, 0.))
        sell = (1.00, 0, .04, .99, 3, .10, cfg, m.Scenario("test"))
        self.assertEqual(m.customer_fill(m.Quote(.98, 1.04, 2, 3, 0), *sell), (2, .98))
        self.assertEqual(m.customer_fill(m.Quote(.96, 1.04, 2, 3, 0), *sell), (0, 0.))

    def test_terminal_cash_has_bilateral_costs_and_conserves_account(self):
        cfg = m.SimulationConfig()
        scenario = m.Scenario("test")
        a = m.Account(100_000, 100, 100, "call", 25, contracts=2, shares=-70)
        p, fee = m.stock_terms(cfg, scenario, 100, 70)
        cash, mark, fees = m.terminal_cash(cfg, scenario, a, 100, 4)
        self.assertAlmostEqual(mark, 100_000 + 800 - 7000)
        self.assertAlmostEqual(cash, 100_000 + 2 * 100 * 3.97 - 70 * p - fee - .04)
        self.assertAlmostEqual(fees, fee + .04)
        self.assertEqual((a.contracts, a.shares, a.cash), (2, -70, 100_000))
        a.contracts, a.shares = -3, 90
        p, fee = m.stock_terms(cfg, scenario, 100, -90)
        cash, mark, fees = m.terminal_cash(cfg, scenario, a, 100, 4)
        self.assertAlmostEqual(cash, 100_000 - 3 * 100 * 4.03 + 90 * p - fee - .06)
        self.assertLess(cash, mark)

    def test_frozen_prefix_and_next_event_hedging(self):
        cfg = m.SimulationConfig(seed=3, steps=10, arrival_probability=1.)
        p = m.POLICIES[0]
        paths = ([100., 100.2, 100., 99.96, 100.04, 100.03] + [100.07] * 5,
                 [100., 100.2, 100., 99.96, 100.04, 100.03] + [103.00] * 5)
        outputs = tuple(m.replay(3, m.SCENARIOS[0], p, spot_path=x, audit=True, cfg=cfg) for x in paths)
        prefix = [[t for t in o["trace"] if t[0] <= 5] for o in outputs]
        self.assertTrue(prefix[0], "nontrivial prefix evidence required")
        self.assertEqual(*prefix)
        self.assertTrue(all(t[0] == t[1] + 1 for o in outputs for t in o["trace"]))
        self.assertTrue(any(t[2] == "stock" for t in outputs[0]["trace"]))

    def test_no_external_orders_or_pnl_without_customers(self):
        cfg = m.SimulationConfig(seed=3, steps=8, arrival_probability=0.)
        one = m.replay(3, m.SCENARIOS[0], m.POLICIES[0], audit=True, cfg=cfg)
        self.assertEqual(one["trace"], [])
        self.assertEqual((one["cash_pnl"], one["residual_rmse"], one["option_volume"]), (0, 0, 0))

    def test_freeze_is_source_bound_and_tamper_evident(self):
        freeze = loads((m.HERE / "freeze.json").read_text())
        rebound = rebind_runtime(freeze)
        self.assertEqual(rebound["body"]["policy"], freeze["body"]["policy"])
        self.assertIn(m.validated_policy(rebound), m.POLICIES)
        freeze["body"]["policy"]["size"] = 100
        with self.assertRaisesRegex(ValueError, "digest"):
            rebind_runtime(freeze)

    def test_risk_activity_and_confidence_independent(self):
        r = m.replay(3, m.SCENARIOS[0], m.POLICIES[0])
        row = r | {"cash_pnl": 100., "residual_rmse": 400.}
        result = m.aggregates([row] * 8)
        self.assertEqual(result["mean_cash_pnl_ci95"], [100., 100.])
        self.assertFalse(m.risk_pass(result))
        asleep = m.aggregates([r | {"cash_pnl": 0., "residual_rmse": 0., "option_volume": 0}] * 8)
        self.assertTrue(m.risk_pass(asleep))
        self.assertFalse(m.active(asleep))

    def test_quote_size_inventory_symmetric_no_lot_overflow(self):
        cfg = m.SimulationConfig()
        a = m.Account(100_000, 100, 100, "call", 25, contracts=25, shares=-1250)
        q = m.quotes(cfg, a, 100, 3, .5, 1 / (252 * 78), 0, m.POLICIES[0])
        self.assertEqual(q.bid_size, 0)
        self.assertEqual(q.ask_size, 3)
        self.assertGreater(q.ask, q.bid)


if __name__ == "__main__":
    unittest.main()
