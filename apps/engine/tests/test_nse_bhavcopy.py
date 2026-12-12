from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest

from data.nse_bhavcopy import FIELDS, cash_report, compare_archive, verify_paper_baseline
from evidence.storage import atomic_json, digest
from scripts import fyers_daily_feed as fyers


DAY = date(2026, 12, 7)
IDS = {"EXAMPLE.NS": "INE000000001"}
HEADER = "TradDt,BizDt,Sgmt,Src,SsnId,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol,LastPric,FinInstrmId"
ROW = "2026-12-07,2026-12-07,CM,NSE,F1,INE000000001,EXAMPLE,EQ,10,12,9,11.10,27,11.05,400"


def report(rows=(ROW,), day=DAY):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr(f"BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv", "\n".join([HEADER, *rows]))
    return stream.getvalue()


def test_compares_official_close_even_when_last_trade_differs():
    expected = {str(DAY): cash_report(report(), DAY, IDS)}
    values, last, token = expected[str(DAY)]["EXAMPLE.NS"]
    assert values == tuple(map(Decimal, ["10", "12", "9", "11.10", "27"]))
    assert last == Decimal("11.05") and token == "400"
    stamp = int(datetime.fromisoformat("2026-12-07T00:00:00+05:30").timestamp())
    candle = [stamp, 10, 12, 9, 11.10, 27]
    sample = dict(reference=dict(instruments=IDS, sessions=[str(DAY)]), candles={"EXAMPLE.NS": [candle]})
    assert compare_archive(sample, IDS, expected) == dict(fields_compared=5, mismatch_count=0, mismatches=[])
    for i, field in enumerate(FIELDS, 1):
        original = candle[i]
        candle[i] = 11.05 if i == 4 else original + 1
        result = compare_archive(sample, IDS, expected)
        assert result["mismatch_count"] == 1 and result["mismatches"][0]["field"] == field
        candle[i] = original
    candle[0] -= 86400
    with pytest.raises(ValueError, match="candle date"):
        compare_archive(sample, IDS, expected)
    sample["candles"]["EXAMPLE.NS"] = []
    with pytest.raises(ValueError, match="Incomplete"):
        compare_archive(sample, IDS, expected)
    sample["reference"]["sessions"] = []
    with pytest.raises(ValueError, match="different instruments or sessions"):
        compare_archive(sample, IDS, expected)


@pytest.mark.parametrize("rows,reason", [
    ([], "Missing"), ([ROW, ROW], "Duplicate"), ([ROW.replace("EQ", "BE")], "Missing"),
    ([ROW.replace("INE000000001", "INE000000002")], "identity"), ([ROW.replace("F1", "F2")], "identity"),
    ([ROW.replace("27,", "27.1,")], "OHLCV"), ([ROW.replace(",9,", ",15,")], "OHLCV"),
    ([ROW.replace("11.10", "NaN")], "OHLCV")])
def test_rejects_ambiguous_or_invalid_records(rows, reason):
    with pytest.raises(ValueError, match=reason):
        cash_report(report(rows), DAY, IDS)


def test_rejects_file_for_wrong_date():
    with pytest.raises(ValueError, match="member"):
        cash_report(report(day=date(2026, 12, 4)), DAY, IDS)


def test_incomplete_or_unreadable_baseline(tmp_path):
    def verify(manifest, days=(str(DAY),)):
        key = digest(manifest)
        atomic_json(tmp_path / key, manifest)
        verify_paper_baseline(tmp_path, key, IDS, days, [])
    def manifest(checksum):
        return dict(format="nse-cm-udiff-final-v1", reports={str(DAY):checksum})

    with pytest.raises(ValueError, match="format"):
        verify([])
    with pytest.raises(ValueError, match="dated final"):
        verify(dict(format="nse-cm-udiff-final-v1", reports={}))
    with pytest.raises(ValueError, match="sessions differ"):
        verify(manifest("a"*64), [])
    with pytest.raises(ValueError, match="invalid checksum"):
        verify(manifest("../reference.json"))
    for raw, reason in [(b"invalid ZIP", "invalid for"), (report(), "lacks matching")]:
        key = digest(raw)
        (tmp_path / key).write_bytes(raw)
        with pytest.raises(ValueError, match=reason):
            verify(manifest(key))


def test_baseline_verifies_only_its_pinned_window(tmp_path):
    from types import SimpleNamespace
    raw = report()
    key = digest(raw)
    (tmp_path / key).write_bytes(raw)
    manifest = dict(format="nse-cm-udiff-final-v1", reports={str(DAY):key})
    atomic_json(tmp_path / digest(manifest), manifest)
    original = SimpleNamespace(session=str(DAY), symbol="EXAMPLE.NS", open=10, high=12, low=9, close=11.10, volume=27)
    later = SimpleNamespace(session="2026-12-08", symbol="EXAMPLE.NS", open=14, high=15, low=13, close=14, volume=90)
    verify_paper_baseline(tmp_path, digest(manifest), IDS, [original.session, later.session], [original, later])
    original.close = 11.05
    with pytest.raises(ValueError, match="ClsPric disagrees"):
        verify_paper_baseline(tmp_path, digest(manifest), IDS, [original.session, later.session], [original, later])


def test_publisher_binds_baseline_and_rejects_changed_fields_before_replacement(tmp_path):
    raw = report()
    report_id = digest(raw)
    (tmp_path / report_id).write_bytes(raw)
    baseline = dict(format="nse-cm-udiff-final-v1", reports={str(DAY):report_id})
    key = digest(baseline)
    atomic_json(tmp_path / key, baseline)
    reference = dict(instruments=IDS, price_basis="raw", raw_price_source="NSE final close", actions_source="Fixture",
        calendar_source="Fixture", settlement_source="Fixture", calendar_version="fixture", rules_version="fixture",
        raw_price_baseline_sha256=key, actions_complete_through="2026-12-10T12:00Z", actions=[],
        sessions=[dict(date=day, open=f"{day}T03:45Z", close=f"{day}T10:15Z", settlement=f"{settle}T12:00Z")
                  for day,settle in [("2026-12-07","2026-12-08"),("2026-12-08","2026-12-09")]])
    path = tmp_path / "reference.json"
    atomic_json(path, reference)
    target = tmp_path / "fyers-IN-1d.json"
    stamp = int(datetime.fromisoformat("2026-12-07T00:00:00+05:30").timestamp())
    class Client:
        close = 11.05
        def candles(self, *args):
            return [[stamp, 10, 12, 9, self.close, 27]]
    client = Client()
    kwargs = dict(clock=lambda: datetime(2026, 12, 7, 13, tzinfo=timezone.utc), nse_source_directory=tmp_path)
    with pytest.raises(ValueError, match="ClsPric disagrees"):
        fyers.publish(path, tmp_path, client, **kwargs)
    assert not target.exists()
    client.close = 11.10
    assert fyers.publish(path, tmp_path, client, **kwargs) == 1
    original = target.read_bytes()
    assert key in fyers.Feed.model_validate_json(original).source
    assert fyers.publish(path, tmp_path, client, **kwargs) == 1
    (tmp_path / report_id).write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum mismatch"):
        fyers.publish(path, tmp_path, client, **kwargs)
    assert target.read_bytes() == original
    (tmp_path / report_id).write_bytes(raw)
    with pytest.raises(ValueError, match="both"):
        fyers.publish(path, tmp_path, client, clock=kwargs["clock"])
    del reference["raw_price_baseline_sha256"]
    atomic_json(path, reference)
    with pytest.raises(ValueError, match="identity"):
        fyers.publish(path, tmp_path, client, clock=kwargs["clock"])
    assert target.read_bytes() == original
