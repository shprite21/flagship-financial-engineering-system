"""Independent same-asset counterexamples for the research-only CLI."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

import netting


def hand_ledger():
    ds = ("2026-01-02", "2026-01-05", "2026-01-06", "2026-01-07")
    a, b, c, d = ds
    borrowing_1 = 6 * 100 * .03 / 252
    borrowing_2 = 6 * 110 * .03 / 252
    mark = dict(zip(ds, ({"A": 100}, {"A": 100}, {"A": 110}, {"A": 95})))
    trades = [
        dict(date=b, signal_date=a, strategy="left", asset="A", quantity=10, price=100.03,
             commission=.20006, slippage=.30, cash_flow=-1000.50006, accepted=True),
        dict(date=b, signal_date=a, strategy="right", asset="A", quantity=-6, price=99.97,
             commission=.119964, slippage=.18, cash_flow=599.700036, accepted=True),
        dict(date=c, signal_date=b, strategy="left", asset="A", quantity=-4, price=109.967,
             commission=.0879736, slippage=.132, cash_flow=439.7800264, accepted=True),
        dict(date=d, signal_date=c, strategy="left", asset="A", quantity=100, price=95.0285,
             commission=0.0, slippage=0.0, cash_flow=0.0, accepted=False),
    ]
    equity = [
        dict(date=a, equity=1000., cash=1000., commission=0., slippage=0., borrow=0., positions={"A": 0}),
        dict(date=b, equity=999.199976, cash=599.199976, commission=.320024,
             slippage=.48, borrow=0., positions={"A": 4}),
        dict(date=c, equity=1038.9800024-borrowing_1, cash=1038.9800024-borrowing_1, commission=.4079976,
             slippage=.612, borrow=borrowing_1, positions={"A": 0}),
        dict(date=d, equity=1038.9800024-borrowing_1-borrowing_2, cash=1038.9800024-borrowing_1-borrowing_2,
             commission=.4079976, slippage=.612, borrow=borrowing_1+borrowing_2, positions={"A": 0}),
    ]
    return dict(configuration=dict(initial_cash=1000, commission_bps=2, slippage_bps=3, annualization=252,
                                   annual_borrow_rate=.03), equity=equity, trades=trades), mark


class NettingTests(unittest.TestCase):
    def test_same_day_same_asset_cross_and_later_borrow(self):
        account, mark = hand_ledger()
        result = netting.net_path(account, mark)
        self.assertAlmostEqual(result["gross"]["reference_notional"], 2040)
        self.assertAlmostEqual(result["netted"]["reference_notional"], 840)
        self.assertAlmostEqual(result["gross"]["borrow"], .15)
        self.assertEqual(result["netted"]["borrow"], 0)
        self.assertAlmostEqual(result["rows"][1]["cumulative_savings"], .60)
        self.assertAlmostEqual(result["rows"][-1]["cumulative_savings"], .75)
        self.assertEqual(netting.report(result)["uncertainty"]["reason"], "Fewer than three full chronological blocks")

    def test_inconsistency_aborts(self):
        original, mark = hand_ledger()
        for key, value in (("signal_date", "2026-01-05"), ("price", 100.04),
                           ("cash_flow", 42), ("asset", "B"), ("quantity", 2.5)):
            account = deepcopy(original)
            account["trades"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                netting.net_path(account, mark)
        original["equity"][-1]["positions"]["A"] = 10
        with self.assertRaises(ValueError):
            netting.net_path(original, mark)

    def test_no_cross_no_savings_and_no_lookahead(self):
        # Use the actual source account for unnetted opposite dates/assets, then validate with independent logic.
        import importlib.util
        if not all(importlib.util.find_spec(x) for x in ("numpy", "pydantic")):
            self.skipTest("Requires the FES engine environment")
        sys.path.insert(0, str(netting.ROOT / "apps" / "engine"))
        from qresearch.equity_account import AccountConfig, simulate_account
        prices = [[100., 100.], [101., 99.], [103., 97.], [104., 96.]]
        dates = list(hand_ledger()[1])
        targets = [[[.3, 0], [0, -.3]]] * len(dates)
        cfg = AccountConfig(initial_cash=1000)
        marks = {d: dict(zip(("A", "B"), p)) for d, p in zip(dates, prices)}
        original = simulate_account(prices, dates, targets, ["left", "right"], ["A", "B"], cfg)
        result = netting.net_path(original, marks)
        self.assertAlmostEqual(result["rows"][-1]["cumulative_savings"], 0)
        prices[-1][0] = 150.
        marks[dates[-1]]["A"] = 150.
        changed = simulate_account(prices, dates, targets, ["left", "right"], ["A", "B"], cfg)
        self.assertEqual(result["rows"][:-1], netting.net_path(changed, marks)["rows"][:-1])

    def test_archived_cli_is_real_report_not_candidate(self):
        cp = subprocess.run([sys.executable, "-B", str(Path(netting.__file__)), "--archive-only"],
                            capture_output=True, check=True, text=True)
        result = json.loads(cp.stdout)
        self.assertEqual(result["static"]["sessions"], 1255)
        self.assertAlmostEqual(result["static"]["annual_sharpe"], -.50, places=2)
        self.assertAlmostEqual(result["original_hmm"]["annual_sharpe"], -.14, places=2)
        self.assertIsNone(result["netted_hmm"])


if __name__ == "__main__":
    unittest.main()
