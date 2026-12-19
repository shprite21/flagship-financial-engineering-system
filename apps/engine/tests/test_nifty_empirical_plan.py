"""Independent invariants for the NIFTY registration and coverage-only planner."""
from copy import deepcopy
from datetime import timedelta
from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import subprocess
import sys

import tempfile
import unittest

from evidence.storage import canonical, digest

SCRIPT = Path(__file__).resolve().parents[3] / "research" / "validation" / "nifty-empirical" / "plan.py"
SPEC = spec_from_file_location("nifty_plan", SCRIPT)
plan = module_from_spec(SPEC)
SPEC.loader.exec_module(plan)


def encoded(data):
    return canonical(data).encode()


@lru_cache()
def example():
    return plan.build(encoded(plan.synthetic_calendar()))


class NiftyPlanTest(unittest.TestCase):
    def test_registry_bounds_freeze_and_purge(self):
        body = example()["body"]
        groups = body["groups"]
        assert groups["sealed"]["sessions"] == 63 and groups["forward_shadow"]["sessions"] == 20
        assert groups["development_embargo"]["sessions"] == groups["shadow_embargo"]["sessions"] == 6
        assert len(body["folds"]) >= 3
        for fold in body["folds"]:
            train, validation, test = (fold[key] for key in ("train", "validation", "test"))
            assert [train["sessions"], validation["sessions"], test["sessions"]] == [126,42,21]
            assert validation["start_index"] - train["end_index_exclusive"] == 6
            assert test["start_index"] - validation["end_index_exclusive"] == 6
            assert test["end_index_exclusive"] <= groups["development"]["end_index_exclusive"] < groups["sealed"]["start_index"]
        per_day = {x["session"]: x for x in plan.synthetic_calendar()["sessions"]}
        assert len({o["id"] for o in body["origins"]}) == len(body["origins"])
        for row in body["origins"]:
            terms = per_day[row["session"]]
            assert terms["open"] < row["issued"] < row["due"] < row["exit_receipt_deadline"] < terms["close"]
            assert plan.stamp(row["exit_receipt_deadline"]) - plan.stamp(row["due"]) == timedelta(seconds=10)
            assert (plan.stamp(row["due"]) - plan.stamp(row["issued"])).total_seconds() == 60*row["horizon"]
        assert body["empirical_evidence"] == "INSUFFICIENT"
        assert body["execution"] == "disabled" and body["signal"] == "NO SIGNAL"
        assert "rights_and_receipt_truth_not_verified_by_planner" in body["blockers"]
        assert example()["id"] == digest(dict(kind="nifty_empirical_plan_v1", body=body))


    def test_stress_exit_deadline_must_be_strictly_before_session_close(self):
        protocol = plan.read_object(plan.RULES.read_bytes())
        start = plan.stamp("2024-01-01T03:45:00Z")
        due = plan.stamp("2024-01-01T10:00:00Z")
        expected = "2024-01-01T10:00:10Z"
        forecasts = []
        for seconds in (9, 10, 11):
            end = due + timedelta(seconds=seconds)
            rows = plan.clocks([dict(session="2024-01-01",start=start,end=end)], protocol, "0"*64,
                               {"unassigned":(0,1)})
            forecasts.append(next((x for x in rows if x["horizon"] == 60 and x["due"] == plan.time_text(due)), None))
        self.assertEqual(forecasts[:2], [None, None])
        self.assertEqual(forecasts[-1]["exit_receipt_deadline"], expected)

    def test_common_sample_never_imputes_late_or_missing_features(self):
        raw = encoded(plan.synthetic_calendar(1))
        empty = plan.build(raw)
        r, s = [x for x in empty["body"]["origins"] if x["horizon"] == 5][:2]
        def receipt(origin, family):
            return dict(origin=origin["id"], family=family, available_utc=origin["issued"], evidence_sha256="a"*64)
        families = empty["body"]["protocol"]["option_arms"]["full_contract_rank"]
        records = [receipt(r,family) for family in families] + [receipt(s,"spot"),receipt(s,"execution_book")]
        actual = plan.build(raw,encoded({"receipts":records}))["body"]
        h = next(x for x in actual["coverage"] if x["horizon"] == 5)
        assert h["feature_common_origin_ids"] == h["option_common_origin_ids"] == [r["id"]]
        assert h["arm_maximal_count"]["M0"] == h["arm_maximal_count"]["locked_atm_momentum"] == 2
        assert h["arm_maximal_count"]["full_contract_rank"] == 1
        assert h["arm_maximal_count"]["no_trade"] == h["scheduled"]
        assert actual["empirical_evidence"] == "INSUFFICIENT"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            plan.build(raw,encoded({"receipts":records+[records[0]]}))
        wrong = deepcopy(records)
        wrong[0]["available_utc"] = r["due"]
        with self.assertRaisesRegex(ValueError, "future"):
            plan.build(raw,encoded({"receipts":wrong}))


    def test_coverage_shards_reconcile_and_reject_cross_shard_duplicates(self):
        calendar = encoded(plan.synthetic_calendar(1))
        origin = plan.build(calendar)["body"]["origins"][0]
        def shard(group):
            return encoded({"receipts":[{"origin":origin["id"],"family":group,"available_utc":origin["issued"],
                                         "evidence_sha256":"a"*64}]})
        a, b = shard("spot"), shard("index_futures")
        forward = plan.build(calendar, (a,b))
        self.assertEqual(forward, plan.build(calendar, (b,a)))
        self.assertEqual(plan.build(calendar,a), plan.build(calendar,(a,)))
        self.assertEqual(len(forward["body"]["inputs"]["receipt_shards_sha256"]), 2)
        self.assertTrue(any(r["arm_maximal_count"]["M1"] == 1 for r in forward["body"]["coverage"]))
        with self.assertRaisesRegex(ValueError,"duplicate"):
            plan.build(calendar, (a,a+b" "))
        with self.assertRaisesRegex(ValueError,"count outside bounds"):
            plan.build(calendar, (a,)*9)
        from unittest.mock import patch
        with patch.object(plan,"MAX_COVERAGE_TOTAL",len(a)+len(b)-1):
            with self.assertRaisesRegex(ValueError,"aggregate byte limit"):
                plan.build(calendar, (a,b))

    def test_holdout_registration_and_outcome_injection_rejected(self):
        c = plan.synthetic_calendar()
        c["classification"] = "operator-declared-calendar"
        c["registered_at"] = c["sessions"][-1]["open"]
        with self.assertRaisesRegex(ValueError, "sealed session opens"):
            plan.build(encoded(c))
        c = plan.synthetic_calendar(1)
        c["sessions"][0]["return"] = 100
        with self.assertRaisesRegex(ValueError, "calendar session fields"):
            plan.build(encoded(c))
        with self.assertRaisesRegex(ValueError, "Duplicate JSON"):
            plan.build(b'{"venue":"XNSE","venue":"UNKNOWN"}')


    def test_cli_clean_replay_and_tamper_rejection(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        tmp_path = Path(self._temporary.name)
        calendar = tmp_path / "calendar.json"
        calendar.write_bytes(encoded(plan.synthetic_calendar(2)))
        args = [sys.executable,"-B",str(SCRIPT),str(calendar)]
        first = subprocess.run(args,capture_output=True,check=True).stdout
        p = tmp_path / "saved.json"
        p.write_bytes(first.rstrip(b"\r\n") + b"\r\n")
        expected = subprocess.run(args+["--verify",str(p)],capture_output=True,check=True).stdout
        assert expected == first
        body = json.loads(first)["body"]
        assert body["blockers"][0] == "insufficient_sessions_for_complete_development_sealed_and_forward_windows"
        corrupted = json.loads(first)
        corrupted["body"]["signal"] = "BUY"
        corrupted["id"] = digest(dict(kind="nifty_empirical_plan_v1", body=corrupted["body"]))
        p.write_bytes(encoded(corrupted)+b"\n")
        cp = subprocess.run(args+["--verify",str(p)],capture_output=True)
        assert cp.returncode != 0 and b"Recomputed plan does not match" in cp.stderr


if __name__ == '__main__':
    unittest.main()
