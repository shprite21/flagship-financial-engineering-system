"""Hand-worked synthetic reconciliation; no simulated quote or market records."""
from copy import deepcopy
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

FOLDER = Path(__file__).resolve().parents[3] / "research" / "validation" / "nifty-empirical"
sys.path.insert(0,str(FOLDER))
from plan import build, canonical, synthetic_calendar
from score import summarize


def encode(item):
    return canonical(item).encode()


def demo():
    calendar = encode(synthetic_calendar(1))
    initial = build(calendar)
    two = [x for x in initial["body"]["origins"] if x["horizon"] == 5][:2]
    families = initial["body"]["protocol"]["option_arms"]["full_contract_rank"]
    receipts = {"receipts":[dict(origin=x["id"],family=f,available_utc=x["issued"],evidence_sha256="a"*64)
                            for x in two for f in families]}
    receipt = encode(receipts)
    frozen = build(calendar,receipt)
    outcomes = dict(classification="synthetic-fixture-outcomes",plan_id=frozen["id"],synthetic_source_sha256="b"*64,
                    partition="unassigned",horizon=5,rows=[])
    for scenario in ("reference","slippage","latency_and_cost"):
        for n,row in enumerate(two):
            full = (("filled",100000),("nonfill",-200))[n]
            if scenario=="latency_and_cost" and not n:
                full = ("unpriced",None)
            if scenario=="slippage" and not n:
                full = ("filled",80000)
            for arm, (status, pnl) in (("no_trade",("no_trade",0)),("locked_atm_momentum",("filled",10000)),
                                        ("full_contract_rank",full)):
                outcomes["rows"].append(dict(origin=row["id"],arm=arm,scenario=scenario,status=status,
                                             net_pnl_paise=pnl,recorded_at=row["exit_receipt_deadline"]))
    return calendar, receipt, frozen, outcomes


class OutcomeTest(unittest.TestCase):
    def test_paired_amounts_and_gates(self):
        _, _, frozen, declared = demo()
        result = summarize(encode(declared),frozen)["body"]
        self.assertEqual(result["common_opportunities"],2)
        self.assertFalse(result["promotion"])
        self.assertEqual(result["signal"],"NO SIGNAL")
        by = {(x["scenario"],x["arm"]):x for x in result["summaries"]}
        self.assertEqual(by["reference","full_contract_rank"]["net_inr"],"998.000000")
        self.assertEqual(by["reference","full_contract_rank"]["nonfill"],1)
        self.assertEqual(by["reference","no_trade"]["no_trade"],2)
        self.assertIsNone(by["latency_and_cost","full_contract_rank"]["net_inr"])
        self.assertIsNone(by["reference","regime_filtered_atm"]["net_inr"])
        pair = {(x["scenario"],x["candidate"],x["control"]):x for x in result["paired_net_inr"]}
        self.assertEqual(pair["reference","full_contract_rank","no_trade"]["delta_net_inr_per_common_origin"],"499.000000")
        self.assertEqual(pair["slippage","full_contract_rank","locked_atm_momentum"]["delta_net_inr_per_common_origin"],"299.000000")
        self.assertIsNone(pair["latency_and_cost","full_contract_rank","no_trade"]["delta_net_inr_per_common_origin"])
        self.assertEqual(pair["latency_and_cost","full_contract_rank","no_trade"]["matched_priced"],1)

    def test_invalid_scopes_dates_and_statuses(self):
        _, _, frozen, declared = demo()
        for key,value in (("recorded_at","2023-12-31T00:00:00Z"),("origin","f"*64),
                          ("net_pnl_paise",1),("status","filled")):
            changed = deepcopy(declared)
            changed["rows"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                summarize(encode(changed),frozen)
        for key,value in (("classification","authorized-live"),("plan_id","e"*64)):
            changed = deepcopy(declared)
            changed[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                summarize(encode(changed),frozen)
        changed = deepcopy(declared)
        changed["rows"].append(changed["rows"][0])
        with self.assertRaisesRegex(ValueError,"duplicate"):
            summarize(encode(changed),frozen)

    def test_cli_requires_bit_exact_plan(self):
        calendar, receipt, frozen, declared = demo()
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name,body in (("calendar",calendar),("receipt",receipt),("plan",encode(frozen)+b"\r\n"),
                              ("outcomes",encode(declared))):
                (root/name).write_bytes(body)
            args = [sys.executable,"-B",str(FOLDER/"score.py"),str(root/"calendar"),str(root/"plan"),
                    str(root/"outcomes"),"--coverage",str(root/"receipt")]
            run = subprocess.run(args,capture_output=True,check=True)
            self.assertEqual(json.loads(run.stdout),summarize(encode(declared),frozen))
            (root/"plan").write_bytes(encode(frozen)+b" \n")
            run = subprocess.run(args,capture_output=True)
            self.assertNotEqual(run.returncode,0)
            self.assertIn(b"differs from the reconstructed manifest",run.stderr)


if __name__ == "__main__":
    unittest.main()
