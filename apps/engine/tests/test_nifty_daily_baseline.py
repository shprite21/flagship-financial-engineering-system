"""Tests use deliberately artificial options reports, not real prices or fills."""
import csv
from datetime import date
import importlib.util
from io import StringIO
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile, ZipInfo

import pytest

from data import nse_fo_daily
from data.nse_fo import HEADER, report_name
from evidence.storage import canonical, digest

HERE = Path(__file__).resolve().parents[3] / "research/validation/nifty-empirical"
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("nifty_daily_baseline", HERE / "daily_baseline.py")
baseline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(baseline)

DAYS = ["2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08", "2026-12-10", "2026-12-11"]
SPOT = [100, 101, 110, 110, 120, 120]
CALL = [4, 5, 10, 14, 20, 19]
PUT = [8, 7, 9, 6, 15, 18]
AUDIT = "2026-12-12T13:00:00Z"


def write_report(folder, i, *, received=None, call=None, put=None, spot=None, no_volume=None, lot=7):
    day = DAYS[i]
    common = {k: "" for k in HEADER}
    p = SPOT[i] if spot is None else spot
    common.update(TradDt=day, BizDt=day, Sgmt="FO", Src="NSE", SsnId="F1",
                  TckrSymb="NIFTY", NewBrdLotQty=lot, UndrlygPric=p)
    content = StringIO()
    csv_records = csv.DictWriter(content, fieldnames=HEADER)
    csv_records.writeheader()

    def row(token, expiry, side, strike, price):
        inactive = side == no_volume and expiry == "2026-12-31" and strike == 100
        return {**common, "FinInstrmTp": "IDO" if side else "IDF", "FinInstrmId": i * 100 + token,
                "XpryDt": expiry, "FininstrmActlXpryDt": expiry, "OptnTp": side, "StrkPric": strike,
                "OpnPric": price if not inactive else 0, "HghPric": price if not inactive else 0,
                "LwPric": price if not inactive else 0, "ClsPric": price, "LastPric": price,
                "PrvsClsgPric": price, "SttlmPric": price, "OpnIntrst": 13, "ChngInOpnIntrst": 0,
                "TtlTradgVol": 0 if inactive else 20, "TtlTrfVal": 0 if inactive else 713,
                "TtlNbOfTxsExctd": 0 if inactive else 8}

    c, p = CALL[i] if call is None else call, PUT[i] if put is None else put
    if i <= 3:
        csv_records.writerow(row(1, "2026-12-08", "CE", 100, c + 20))
        csv_records.writerow(row(2, "2026-12-08", "PE", 100, p + 20))
    csv_records.writerow(row(3, "2026-12-31", "CE", 100, c))
    csv_records.writerow(row(4, "2026-12-31", "PE", 100, p))
    csv_records.writerow(row(5, "2026-12-31", "CE", 120, c + 10))
    csv_records.writerow(row(6, "2026-12-31", "PE", 120, p + 10))
    csv_records.writerow(row(7, "2026-12-31", "", "", 150))
    archive = folder / f"{day}.zip"
    with ZipFile(archive, "w") as zipped:
        zipped.writestr(ZipInfo(report_name(date.fromisoformat(day)), date_time=(1980, 1, 1, 0, 0, 0)),
                       content.getvalue())
    raw = archive.read_bytes()
    receipt = {"archive": digest(raw), "archive_bytes": len(raw), "file_kind": "zip", "session": day,
               "received": received or day + "T11:00:00Z", "classification": "synthetic-fixture"}
    (folder / f"{day}.receipt.json").write_text(canonical(receipt), encoding="utf-8")
    return archive


@pytest.fixture
def example(tmp_path, monkeypatch):
    raw = canonical({"classification": "synthetic-fixture", "venue": "XNSE", "calendar_source_sha256": "1" * 64,
                     "registered_at": "2026-12-01T01:00:00Z",
                     "sessions": [{"session": day, "open": day + "T03:45:00Z", "close": day + "T10:00:00Z"}
                                  for day in DAYS]}).encode()
    calendar = tmp_path / "calendar.json"
    calendar.write_bytes(raw)
    for i in range(len(DAYS)):
        write_report(tmp_path, i)
    def selected_fixture(session, *, file_kind="zip"):
        # Test-scoped artificial fixture registry. Production code remains restricted to built-ins.
        day = session.isoformat()
        return (tmp_path / f"{day}.{file_kind}").read_bytes(), nse_fo_daily.load_receipt(
            tmp_path / f"{day}.receipt.json")
    monkeypatch.setattr(nse_fo_daily, "fixture_files", selected_fixture)
    return calendar


def comparison(calendar, *, stop=AUDIT):
    return baseline.build(calendar.read_bytes(), calendar.parent, baseline.stamp(stop))["body"]


def test_nonoverlap_atm_tie_receipt_clock_and_independent_cost_math(example):
    result = comparison(example)
    assert result["scheduled_origins"] == result["fully_paired_origins"] == 2
    one, two = [x["issue"] for x in result["origins"]]
    assert [(one["entry_session"], one["exit_session"]), (two["entry_session"], two["exit_session"])] == [
        (DAYS[2], DAYS[3]), (DAYS[4], DAYS[5])]
    assert one["side"] == "CE" and two["side"] == "ABSTAIN"
    assert set(one["contracts"]) == {"CE", "PE"}
    archives = baseline.load_archives(example.parent, baseline.parse_calendar(example.read_bytes(), baseline.RULES)[2],
                                      baseline.stamp(AUDIT), "synthetic-fixture")
    first_call = next(r for r in archives[DAYS[1]].rows if r.contract_id == one["contracts"]["CE"]["contract_id"])
    second_call = next(r for r in archives[DAYS[3]].rows if r.contract_id == two["contracts"]["CE"]["contract_id"])
    assert first_call.expiry.isoformat() == second_call.expiry.isoformat() == "2026-12-31"
    assert first_call.strike_paise == second_call.strike_paise == 10_000
    assert [x["session"] for x in one["inputs"]] == DAYS[:2]
    assert [x["session"] for x in two["inputs"]] == DAYS[2:4]
    assert result["arm_status_counts"]["prior_close_direction"] == {"abstained": 1, "priced": 1}
    totals = result["entire_calendar_paired_totals"]
    assert totals["per_arm_inr"] == {
        "prior_close_direction": {"base": "27.832000", "stress": "27.496000"},
        "same_atm_call": {"base": "20.559000", "stress": "19.677000"},
        "same_atm_put": {"base": "-0.336000", "stress": "-1.008000"},
        "always_abstain": {"base": "0.000000", "stress": "0.000000"},
    }
    assert totals["candidate_minus_controls_inr"]["same_atm_put"] == {"base": "28.168000", "stress": "28.504000"}
    assert result["signal"] == "NO SIGNAL"
    assert not any(result[k] for k in ("out_of_sample", "actual_fills", "execution_eligible",
                                      "intraday_eligibility", "tradable_returns"))


def test_perturbing_same_day_and_exit_does_not_change_that_issue(example):
    old = comparison(example)
    write_report(example.parent, 2, call=40, spot=12)
    write_report(example.parent, 3, call=4, spot=35)
    new = comparison(example)
    assert old["origins"][0]["issue"] == new["origins"][0]["issue"]
    assert old["origins"][1]["issue"] != new["origins"][1]["issue"]
    assert old["entire_calendar_paired_totals"] != new["entire_calendar_paired_totals"]


def test_receipt_exact_open_visible_one_microsecond_after_hidden(example):
    origin = DAYS[2] + "T03:45:00"
    write_report(example.parent, 1, received=origin + "Z")
    baseline_at_open = comparison(example)
    assert baseline_at_open["origins"][0]["issue"]["status"] == "frozen"
    write_report(example.parent, 1, received=origin + ".000001Z")
    later = comparison(example)
    assert later["origins"][0]["issue"]["reason"] == "required_report_not_received_by_origin"
    assert later["origins"][0]["issue"]["inputs"][0]["session"] == DAYS[0]
    assert later["scheduled_origins"] == 2 and later["fully_paired_origins"] == 1
    assert later["entire_calendar_paired_totals"] is None


@pytest.mark.parametrize("reason", ["late", "no-volume", "missing-day"])
def test_missing_valuations_never_become_cash_or_roll_to_later_session(example, reason):
    if reason == "late":
        write_report(example.parent, 5, received="2026-12-12T13:00:01Z")
    elif reason == "no-volume":
        write_report(example.parent, 5, no_volume="CE")
    else:
        (example.parent / f"{DAYS[5]}.zip").unlink()
        (example.parent / f"{DAYS[5]}.receipt.json").unlink()
    result = comparison(example)
    assert result["entire_calendar_paired_totals"] is None
    assert result["coverage_selection_possible"]
    assert result["common_available_descriptive_totals"]["per_arm_inr"]["prior_close_direction"]["base"] == "27.832000"
    row = result["origins"][-1]
    assert row["issue"]["exit_session"] == DAYS[-1]
    assert row["status"]["same_atm_call"] == {
        "status": "unpriced", "reason": "no_positive_traded_close_mark" if reason == "no-volume"
        else "valuation_report_missing"}
    assert row["status"]["prior_close_direction"]["status"] == "abstained"


def test_lot_changes_are_not_remapped_and_a_partial_source_is_an_error(example):
    write_report(example.parent, 3, lot=8)
    altered = comparison(example)
    assert altered["fully_paired_origins"] == 0 and altered["entire_calendar_paired_totals"] is None
    status = altered["origins"][0]["status"]["prior_close_direction"]
    assert status == {"status": "unpriced", "reason": "exact_dated_contract_or_lot_missing"}
    (example.parent / f"{DAYS[3]}.receipt.json").unlink()
    with pytest.raises(ValueError, match="no matching receipt"):
        comparison(example)


def test_local_source_tampering_and_classification_fail_closed(example):
    archive = example.parent / f"{DAYS[1]}.zip"
    archive.write_bytes(archive.read_bytes()[:-1] + b"x")
    with pytest.raises(ValueError):
        comparison(example)
    private = example.read_bytes().replace(b"synthetic-fixture", b"operator-declared-calendar")
    with pytest.raises(ValueError, match="rights record"):
        baseline.build(private, example.parent, baseline.stamp(AUDIT))


def test_actual_cli_rebuild_and_cross_platform_record_framing(example, monkeypatch):
    monkeypatch.undo()  # Subprocess uses only the importer's unmodified built-in fixtures.
    for day in DAYS:
        raw, receipt = nse_fo_daily.fixture_files(date.fromisoformat(day))
        (example.parent / f"{day}.zip").write_bytes(raw)
        (example.parent / f"{day}.receipt.json").write_bytes(canonical(receipt.model_dump(mode="json")).encode())
    output = example.parent / "evidence.json"
    args = [sys.executable, "-B", str(HERE / "daily_baseline.py"), str(example), str(example.parent),
            "--audit-cutoff", AUDIT]
    initial = subprocess.run(args, check=True, capture_output=True).stdout.rstrip(b"\r\n")
    for framing in (b"", b"\n", b"\r\n"):
        output.write_bytes(initial + framing)
        checked = subprocess.run(args + ["--verify", str(output)], check=True, capture_output=True)
        assert len(checked.stdout.strip()) == 64
    assert b'"scheduled_origins":2' in initial and b'"fully_paired_origins":2' in initial
    assert b'"prior_close_direction":{"abstained":2}' in initial
    output.write_bytes(initial + b" ")
    bad = subprocess.run(args + ["--verify", str(output)], capture_output=True)
    assert bad.returncode == 2 and b"differs" in bad.stderr
