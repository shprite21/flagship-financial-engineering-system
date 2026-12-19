from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from evidence.storage import Store
from monument import paper_forward as ledger

START = datetime(2034, 2, 3, 12, tzinfo=timezone.utc)
SPEC = {
    "schema": "monument-forward-nav-v1",
    "classification": "private-educational-forward-proxy",
    "strategy": "test only: fixed hold",
    "instrument": "Fictional Index Unit",
    "source": "https://fictional-issuer.example/current-nav",
    "source_method": "fictional fixture",
    "capture_clock": "test injected UTC clock",
    "capital_inr": "1200.00",
    "counterfactual": "non-interest cash control",
    "haircut_per_leg_bps": 25,
    "estimator": "test for exact NAV ratio and haircut",
    "omissions": "not an actual transaction",
    "execution": "disabled",
    "windows": {
        "entry": {
            "valuation_date": "2034-02-06",
            "opens_utc": "2034-02-06T10:00:00.000000Z",
            "closes_exclusive_utc": "2034-02-07T03:00:00.000000Z",
        },
        "terminal": {
            "valuation_date": "2034-02-13",
            "opens_utc": "2034-02-13T10:00:00.000000Z",
            "closes_exclusive_utc": "2034-02-14T03:00:00.000000Z",
        },
    },
}


class NavForwardTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "freeze.json"
        self.store = Store(self.root / "registry")
        with patch.object(ledger, "_now", return_value=START):
            self.record = ledger._write_freeze(self.path, SPEC)
            self.assertEqual(ledger._read_freeze(self.path), self.record)
        self.assertEqual(self.store.put(ledger.KIND, self.record["study"]), self.record["id"])

    def admit(self, phase, nav, now, valued_on=None):
        with patch.object(ledger, "_now", return_value=now):
            ledger._record(self.store, self.record, phase, valued_on or SPEC["windows"][phase]["valuation_date"], nav)

    def status(self, now):
        with self.store.db() as con:
            evidence = ledger._read_events(con, self.record)
        return ledger._summary(self.record, evidence, now)

    def test_frozen_before_entry_day_and_present_origin(self):
        with patch.object(ledger, "_now", return_value=datetime(2034, 2, 5, 18, 30, tzinfo=timezone.utc)):
            with self.assertRaisesRegex(ValueError, "Preregistration is closed"):
                ledger._write_freeze(self.root / "late.json", SPEC)
        with patch.object(ledger, "_now", return_value=START):
            with self.assertRaises(FileExistsError):
                ledger._write_freeze(self.path, SPEC)
        self.path.write_text(self.path.read_text(encoding="utf-8").replace("1200.00", "1201.00"), encoding="utf-8")
        with patch.object(ledger, "_now", return_value=START):
            with self.assertRaisesRegex(ValueError, "does not match"):
                ledger._read_freeze(self.path)
        initial = self.status(START)
        self.assertEqual(initial["state"], "awaiting_entry_receipt")
        self.assertEqual(initial["unallocated_paper_cash_inr"], "1200.00")
        self.assertEqual(initial["receipts"], [])
        self.assertEqual((initial["actual_fills"], initial["actual_orders"]), (0, 0))

    def test_window_edges_and_no_historic_or_stale_receipts(self):
        opened, ended = ledger._window(self.record["study"], "entry")
        self.assertEqual(opened, datetime(2034, 2, 6, 10, tzinfo=timezone.utc))
        self.assertEqual(ended, datetime(2034, 2, 7, 3, tzinfo=timezone.utc))
        with self.assertRaisesRegex(ValueError, "not open"):
            self.admit("entry", "100.0000", opened - timedelta(microseconds=1))
        with self.assertRaisesRegex(ValueError, "exact preregistered"):
            self.admit("entry", "100.0000", opened, "2034-02-02")
        for invalid in ("0.0000", "-100.0000", "100", "1.00000", "NaN", "1e2", " 100.0000"):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, "positive published"):
                    self.admit("entry", invalid, opened)
        with self.assertRaisesRegex(ValueError, "not open"):
            self.admit("entry", "100.0000", ended)
        self.assertEqual(self.status(ended)["state"], "entry_missed_cash_only")
        with self.assertRaisesRegex(ValueError, "No prior entry"):
            self.admit("terminal", "102.0000", ledger._window(self.record["study"], "terminal")[0])
        self.assertIsNone(self.status(ended)["terminal_proxy_difference_vs_cash_inr"])

    def test_mark_cash_benchmark_operational_status_and_duplicate_admission(self):
        opened = ledger._window(self.record["study"], "entry")[0]
        self.admit("entry", "100.0000", opened)
        self.admit("entry", "100.0000", opened + timedelta(seconds=1))
        with self.assertRaisesRegex(ValueError, "already recorded"):
            self.admit("entry", "90.0000", opened + timedelta(seconds=2))
        pending = self.status(opened)
        self.assertEqual(len(pending["receipts"]), 1)
        self.assertEqual(pending["entry_proxy_allocation_inr"], "1200.00")
        self.assertIsNone(pending["terminal_proxy_value_inr"])
        self.assertEqual(pending["state"], "proxy_open_awaiting_terminal_receipt")
        terminal_end = ledger._window(self.record["study"], "terminal")[1]
        self.admit("terminal", "110.0000", terminal_end - timedelta(microseconds=1))
        after = self.status(terminal_end)
        self.assertEqual(after["state"], "terminal_proxy_mark_complete")
        self.assertEqual(after["terminal_proxy_value_inr"], "1320.00")
        self.assertEqual(after["terminal_haircut_proxy_value_inr"], "1313.41")
        self.assertEqual(after["terminal_haircut_proxy_difference_vs_cash_inr"], "113.41")
        self.assertEqual(after["terminal_proxy_difference_vs_cash_inr"], "120.00")
        self.assertEqual(after["actual_fills"], 0)

    def test_unpriced_terminal_has_no_outcome_even_on_matching_late_nav(self):
        opened = ledger._window(self.record["study"], "entry")[0]
        self.admit("entry", "100.0000", opened)
        _, terminal_end = ledger._window(self.record["study"], "terminal")
        with self.assertRaisesRegex(ValueError, "not open"):
            self.admit("terminal", "100.0000", terminal_end)
        after = self.status(terminal_end)
        self.assertEqual(after["state"], "terminal_unpriced")
        self.assertIsNone(after["terminal_proxy_value_inr"])
        self.assertIsNone(after["terminal_haircut_proxy_difference_vs_cash_inr"])
        self.assertEqual(len(after["receipts"]), 1)

    def test_concurrent_different_entry_cannot_append_twice_or_edit_receipt(self):
        opened = ledger._window(self.record["study"], "entry")[0]

        def admit_different(nav):
            try:
                ledger._record(self.store, self.record, "entry", "2034-02-06", nav)
                return True
            except ValueError as exc:
                self.assertIn("already recorded", str(exc))
                return False

        with patch.object(ledger, "_now", return_value=opened):
            with ThreadPoolExecutor(max_workers=2) as executor:
                result = list(executor.map(admit_different, ("100.0000", "110.0000")))
        self.assertEqual(sorted(result), [False, True])
        with self.store.db() as con, self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            con.execute("UPDATE events SET body='{}'")
        self.assertEqual(len(self.status(opened)["receipts"]), 1)

    def test_restore_origin_to_new_db_keeps_freeze_and_refuses_late_or_forged_origin(self):
        snapshot = self.root / "initial.json"
        initial = self.status(START)
        snapshot.write_text(json.dumps(initial), encoding="utf-8")
        replacement = self.root / "restored"
        opened = ledger._window(self.record["study"], "entry")[0]
        with patch.object(ledger, "_now", return_value=opened - timedelta(microseconds=1)):
            restored = ledger._restore_origin(self.record, replacement, snapshot)
            self.assertEqual(restored.get(self.record["id"], ledger.KIND), self.record["study"])
            self.assertEqual(restored.events(self.record["id"]), [])
            with self.assertRaises(FileExistsError):
                ledger._restore_origin(self.record, replacement, snapshot)
            snapshot.write_text(json.dumps({**initial, "actual_fills": 1}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not the exact empty pre-entry checkpoint"):
                ledger._restore_origin(self.record, self.root / "forged", snapshot)
            self.assertFalse((self.root / "forged").exists())
        with patch.object(ledger, "_now", return_value=opened):
            with self.assertRaisesRegex(ValueError, "once capture opens"):
                ledger._restore_origin(self.record, self.root / "late", snapshot)
        self.assertFalse((self.root / "late").exists())

    def test_future_receipt_not_visible_and_unexpected_ledger_action_fails(self):
        opened = ledger._window(self.record["study"], "entry")[0]
        self.admit("entry", "100.0000", opened)
        with self.assertRaisesRegex(ValueError, "cannot appear before"):
            self.status(opened - timedelta(microseconds=1))
        self.store.event(self.record["id"], "manually-added", {})
        with self.assertRaisesRegex(ValueError, "Unexpected event"):
            self.status(opened)


if __name__ == "__main__":
    unittest.main()
