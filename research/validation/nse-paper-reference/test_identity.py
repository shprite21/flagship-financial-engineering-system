import json
from copy import deepcopy
from datetime import date, timedelta
from io import BytesIO
from zipfile import ZipFile

import pytest

from identity import HERE, SOURCES, as_of_bonus, observed, verify_receipts


def test_later_disclosure_does_not_backdate_bonus_availability():
    reports = json.loads((HERE / "bonus.json").read_bytes())["events"]
    for row in json.loads((HERE / "identity.json").read_bytes())["events"]:
        event = reports[row["symbol"]]
        published = date.fromisoformat(event["disclosure"])
        for day in (date.fromisoformat(row["trade_ex_date"]), published):
            assert as_of_bonus(event, day)["facts"] == {}
        later = as_of_bonus(event, published + timedelta(days=1))
        assert later["facts"] == event
        assert later["sellable_from"] is None and later["account_credit"] is None
    assert reports["BAJAJFINSV"]["allotment"] < reports["BAJAJFINSV"]["listing"]
    assert reports["BAJFINANCE"]["listing"] is None


def test_reacquisition_requires_exact_exchange_content():
    pinned = json.loads((HERE / "identity.json").read_bytes())["sources"]
    fresh = deepcopy(pinned)
    for key, row in fresh.items():
        row.update(captured_utc="2026-12-13T03:00:00Z", last_modified=None, url=SOURCES[key][-1])
    verify_receipts(fresh, pinned)
    for key in SOURCES:
        for field, value in (("sha256", "0"*64), ("size", 0), ("url", "https://example.org/file")):
            changed = deepcopy(fresh)
            changed[key][field] = value
            with pytest.raises(ValueError, match="source differs"):
                verify_receipts(changed, pinned)
    fresh.pop("2022-09-13")
    with pytest.raises(ValueError, match="inventory"):
        verify_receipts(fresh, pinned)


def test_file_date_and_identifier_are_independent_from_trade_notice():
    def sample(n):
        buf = BytesIO()
        with ZipFile(buf, "w") as archive:
            archive.writestr("sample.csv", "SYMBOL,SERIES,TIMESTAMP,ISIN\n" +
                             "BAJAJFINSV,EQ,13-SEP-2022,INE918I01018\n"*n)
        return buf.getvalue()
    assert observed(sample(1), "2022-09-13", "BAJAJFINSV") == "INE918I01018"
    with pytest.raises(ValueError, match="trading date"):
        observed(sample(1), "2022-09-14", "BAJAJFINSV")
    for n in (0, 2):
        with pytest.raises(ValueError):
            observed(sample(n), "2022-09-13", "BAJAJFINSV")
