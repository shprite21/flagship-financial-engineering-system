from copy import deepcopy
from datetime import datetime, timedelta
import json

import pytest

from bonus_admission import ARCHIVE, FILE, SOURCES, audit, extract, reconcile, views
from data.bonus_admission import admission_view


def test_retained_admission_and_causal_views():
    record = json.loads(FILE.read_bytes())
    assert set(record["sources"]) == set(SOURCES)
    for name, source in record["sources"].items():
        assert source["url"] in SOURCES[name] and source["size"] > 0
    assert views(record) == record["views"]
    before, announced, corrected, record_day, allocation_day, listing, after, unseen, seen = views(record)
    assert not before["visible"] and not unseen["visible"]
    assert announced["annexure_isin"] == "INE296A01024" and not announced["corrected_isin"]
    assert corrected["corrected_isin"] == "INE296A01032"
    assert corrected["announced_admission"] == "2025-06-18"
    for row in [announced, corrected, record_day, allocation_day]:
        assert not row["effective_admission"] and not row["allotment"]
    assert listing["effective_admission"] == "2025-06-18"
    assert listing["allotment"] == "2025-06-17" and listing["allotted_units"] == 4_971_429_216
    assert list(listing["cash_file_isins"]) == ["2025-06-17"]
    assert after["cash_file_isins"] == seen["cash_file_isins"] == {
        "2025-06-17": "INE296A01032", "2025-06-18": "INE296A01032"}
    assert all(x["account_credit"] is None and x["sellable_from"] is None for x in views(record))


def test_delayed_correction_and_future_perturbations():
    record = json.loads(FILE.read_bytes())
    first = record["views"][1]
    changed = deepcopy(record)
    changed.update(corrected_isin="NEW", allotted_units=-1, reports={"2025-06-18": "OTHER"})
    assert admission_view(changed, datetime.fromisoformat(first["cutoff"]), reconstruction=True) == first
    latest = datetime.fromisoformat(record["views"][-1]["cutoff"])
    for name in ("CML68469", "CML68472"):
        delayed = deepcopy(record)
        receipt = latest + timedelta(microseconds=1)
        delayed["sources"][name]["captured_utc"] = receipt.isoformat()
        view = admission_view(delayed, latest)
        assert view["corrected_isin"] is None and view["effective_admission"] is None
        assert admission_view(delayed, receipt)["effective_admission"] == "2025-06-18"
    with pytest.raises(ValueError, match="offset"):
        admission_view(record, latest.replace(tzinfo=None))
    changed["sources"]["CML68469"]["captured_utc"] = "2025-06-09T00:00:00Z"
    with pytest.raises(ValueError, match="clock"):
        admission_view(changed, latest)


@pytest.mark.skipif(not (ARCHIVE / "receipts.json").exists(), reason="private NSE admission receipts absent")
def test_original_bytes_and_negative_controls():
    assert audit(ARCHIVE) == json.loads(FILE.read_bytes())
    pages, reports, _ = extract(ARCHIVE)
    for key, before, after in [
        ("CML68455", "6214286520", "6214286519"),
        ("CML68469", "68455", "68454"),
        ("allotment", "4,97,14,29,216", "4,97,14,29,215"),
        ("CML68472", "INE296A01032", "INE296A01024"),
    ]:
        with pytest.raises(ValueError):
            reconcile({**pages, key: pages[key].replace(before, after)}, reports)
    with pytest.raises(ValueError):
        reconcile(pages, {"2025-06-17": "INE296A01032"})
