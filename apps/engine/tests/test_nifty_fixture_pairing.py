"""Independent numeric and chronological checks over the published fixture family."""
from functools import lru_cache
from pathlib import Path
import sys
import unittest

FOLDER=Path(__file__).resolve().parents[3]/"research"/"validation"/"nifty-empirical"
sys.path.insert(0,str(FOLDER))
from evidence.storage import digest
import fixture_pairing as pairing


@lru_cache()
def measured():
    return pairing.run()


class PairingTest(unittest.TestCase):
    def test_ask_to_bid_fixture_math(self):
        # 50 underlying units, +2.75/each, less 40 trade fees and 5 for two ticks.
        self.assertEqual(pairing.quote_pnl("101.25","104.00",50,".05",2000,1),(9750,9250))
        # A price increase in the midpoint does not cover crossing the spread.
        self.assertEqual(pairing.quote_pnl("102","102.50",50,".05",2000,1),(-1500,-2000))

    def test_same_seed_and_clock_incompatibility_cannot_be_market_evidence(self):
        wrapper = measured()
        body = wrapper["body"]
        self.assertEqual(wrapper["id"],digest(dict(kind="nifty_fixture_pairing_v1",body=body)))
        self.assertEqual(body["native_opportunities"],96)
        self.assertEqual(body["distinct_spot_paths"],1)
        self.assertIsNone(body["inference"]["confidence_interval"])
        self.assertEqual(body["execution"],"disabled")
        for f in body["fixtures"]:
            self.assertEqual(f["disjoint_native_receipt_windows"],2)
            self.assertTrue(all(n==0 for n in f["empirical_exit_windows_with_any_simultaneous_tape_marks"].values()))
            self.assertEqual([r["minute"] for r in f["opportunities"]],list(range(21,45)))
            for row in f["opportunities"]:
                self.assertLess(row["cutoff"],row["target"])
                self.assertEqual(row["arms"]["no_trade"]["base_paise"],0)
                for label,outcome in row["arms"].items():
                    if outcome["status"]=="modeled_round_trip":
                        self.assertLess(row["cutoff"],outcome["entry_received"])
                        self.assertLess(row["target"],outcome["exit_received"])
                        self.assertLess(outcome["entry_sequence"],outcome["exit_sequence"])

    def test_unpriced_arm_blocks_a_paired_point_estimate(self):
        body = measured()["body"]
        row = body["fixtures"][0]["opportunities"][0]
        degraded = {**row, "arms": {**row["arms"], "illustrative_quote_gate":
                     {"status":"unpriced","base_paise":None,"stress_paise":None}}}
        view = pairing._compare([degraded])
        self.assertTrue(all(p["priced_or_explicit_zero"] == 0 and p["paired_net_inr"] is None
                            for p in view["pairs"]))


if __name__=="__main__":
    unittest.main()
